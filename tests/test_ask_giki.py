"""Ask GIKI: one consolidated answer from official evidence, edition handling, de-duplication, discreet citations, no invention.

Offline: the passages are verbatim official text (tests/data/ask_giki_excerpts.py) stored in the test database under test-only
giki.edu.pk URLs; embeddings are switched off (full-text path) and the language model is replaced by a scripted stand-in, so these
tests exercise retrieval, ranking and the answer contract without calling external services.
"""
import json
import re

import pytest

from app import db
from app.knowledge import answer, chunking, embeddings
from app.services import courses, knowledge
from tests.data.ask_giki_excerpts import EXCERPTS as X

BASE = "https://giki.edu.pk/wp-content/uploads/ask-giki-test/"
HB23, HB21, UG25, GRAD = BASE + "handbook-2023-24.pdf", BASE + "handbook-2021-22.pdf", BASE + "ug-prospectus-2025.pdf", BASE + "graduate-prospectus.pdf"


def _source(cur, url, title, series, version, chunks):
    cur.execute("""INSERT INTO knowledge_sources (url, title, doc_type, status, series, version_label, fetched_at, full_text)
                   VALUES (%s,%s,'pdf','active',%s,%s,now(),%s) RETURNING source_id""",
                (url, title, series, version, "\n".join(f"<<PAGE {c['page']}>>\n{c['text']}" for c in chunks)))
    sid = cur.fetchone()["source_id"]
    for i, c in enumerate(chunks):
        cur.execute("""INSERT INTO knowledge_chunks (source_id, chunk_index, section, page_from, content, content_hash)
                       VALUES (%s,%s,NULL,%s,%s,%s)""", (sid, i, c["page"], c["text"], chunking.content_hash(c["text"])))
    return sid


@pytest.fixture
def kb(monkeypatch):
    """Official evidence in the test DB; no embeddings and no model unless a test scripts one."""
    monkeypatch.setattr(embeddings, "embed", lambda texts, **k: [None] * len(texts))
    monkeypatch.setattr(answer, "gemini_generate", _unavailable)
    knowledge._CACHE.clear()
    with db.tx() as cur:
        cur.execute("UPDATE knowledge_sources SET status='removed' WHERE url NOT LIKE %s AND status='active'", (BASE + "%",))  # isolate from any indexed documents
        ids = {
            "hb23": _source(cur, HB23, "GIK Institute Student Handbook 2023 24 General Rules Policies and Disicpline", "student_handbook", "2023-24",
                            [X[k] for k in ("handbook_add_drop", "handbook_attendance", "handbook_repeat", "handbook_withdraw", "handbook_probation", "handbook_curfew")]),
            # an older edition of the same handbook that repeats the add/drop rule word for word
            "hb21": _source(cur, HB21, "GIK Institute Student Handbook 2021 22", "student_handbook", "2021-22", [X["handbook_add_drop"]]),
            "ug25": _source(cur, UG25, "Undergraduate Prospectus 2025", "ug_prospectus", "2025", [X["prospectus_change"]]),
            "grad": _source(cur, GRAD, "Graduate Prospectus", None, "2018", [X["graduate_repeat"]]),
        }
    yield ids
    with db.tx() as cur:
        cur.execute("DELETE FROM degree_minors WHERE source_id = ANY(%s)", (list(ids.values()),))
        cur.execute("DELETE FROM course_sources WHERE source_id = ANY(%s)", (list(ids.values()),))
        cur.execute("DELETE FROM academic_programs WHERE code LIKE 'ZZ%%'")
        cur.execute("DELETE FROM knowledge_sources WHERE url LIKE %s", (BASE + "%",))
        cur.execute("UPDATE knowledge_sources SET status='active' WHERE status='removed' AND error IS NULL")
    knowledge._CACHE.clear()


def _unavailable(prompt):
    raise answer.ModelUnavailable("offline test")


class Scripted:
    """Stand-in for the language model: records the prompt and returns a fixed JSON reply."""

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply)


def _no_clutter(text):
    assert "Source:" not in text and "retrieved" not in text.lower(), text
    assert len(re.findall(r"\]\(https://", text)) <= 2, text


# ── Regulations: one consolidated answer, newest edition, no duplicates ──

def test_regulation_question_gives_one_answer_from_the_newest_edition(kb):
    ev = knowledge.search("What is the add/drop policy?", 6)
    urls = [e["source_url"] for e in ev]
    assert urls[0] == HB23                                   # newest edition of the handbook leads
    assert HB21 not in urls                                  # the identical older text is collapsed, not repeated
    r = courses.ask_giki("What is the add/drop policy?")
    assert r["found"] and r["mode"] == "extractive"         # model unavailable -> extractive answer from the best passage
    assert "first three weeks" in r["answer"] and r["answer"].count("first three weeks") == 1
    assert f"]({HB23}#page=16)" in r["answer"]               # discreet link that opens the PDF at the cited page
    _no_clutter(r["answer"])
    assert [s["url"] for s in r["sources"]] == [HB23] and r["sources"][0]["label"] == "Student Handbook 2023-24"
    assert r["passages"][0]["retrieved_at"]                  # traceability kept in the data, not shown in the answer


def test_synthesized_answer_is_consolidated_and_links_only_to_evidence(kb):
    gen = Scripted({"found": True, "used": [1, 2],
                    "answer": "Add or drop a course within the [first three weeks](%s#page=16) of the semester; changes after registration need your "
                              "Dean's approval ([prospectus](%s#page=26)). See also [this blog](https://example.com/x)." % (HB23, UG25)})
    r = knowledge.ask("What is the add/drop policy?", generate=gen)
    assert r["found"] and r["mode"] == "synthesized"
    assert "example.com" not in r["answer"] and "this blog" in r["answer"]   # links outside the evidence are reduced to text
    assert answer.links_in(r["answer"]) == [HB23 + "#page=16", UG25 + "#page=26"]
    _no_clutter(r["answer"])
    assert [s["url"] for s in r["sources"]] == [HB23, UG25]
    prompt = gen.prompts[0]
    assert prompt.index("Student Handbook 2023-24") < prompt.index("Undergraduate Prospectus 2025")   # most authoritative first
    assert "Student Handbook 2021-22" not in prompt                                              # duplicate edition never sent


def test_conditions_are_kept_and_attendance_rule_is_found(kb):
    r = courses.ask_giki("What happens if I fail to meet the mandatory attendance requirement?")
    assert r["found"] and "80%" in r["answer"] and "final examination" in r["answer"]
    assert "Class Rosters" not in r["answer"]                # only the relevant sentences of the passage
    _no_clutter(r["answer"])


def test_university_policy_question(kb):
    r = courses.ask_giki("What are the hostel curfew timings for female students?")
    assert r["found"] and "2300 hours" in r["answer"] and r["sources"][0]["url"] == HB23


def test_graduate_rules_do_not_override_undergraduate_ones(kb):
    ev = knowledge.search("Can I repeat a course to improve my grade?", 6)
    assert ev[0]["source_url"] == HB23
    grad = [e for e in ev if e["source_url"] == GRAD]
    assert not grad or grad[0]["relevance"] < ev[0]["relevance"]
    asked = knowledge.search("Can a graduate (MS) student repeat a course?", 6)
    assert any(e["source_url"] == GRAD for e in asked)      # still available when the student asks about graduate study


# ── Admitting gaps ──────────────────────────────────────────

@pytest.mark.parametrize("q", ["What is the recipe for chicken karahi?", "Who won the cricket world cup?", "How do I renew my passport in Lahore?"])
def test_unanswerable_questions_are_not_invented(kb, q):
    r = courses.ask_giki(q)
    assert r["found"] is False and r["passages"] == [] and r["sources"] == [] and "will not guess" in r["answer"]


def test_model_saying_not_found_is_respected(kb):
    r = knowledge.ask("What are the rules about withdrawing from a course?", generate=Scripted({"found": False, "answer": "", "used": []}))
    assert r["found"] is False and r["passages"] == [] and "will not guess" in r["answer"]


@pytest.mark.parametrize("reply", ["not json at all", json.dumps({"found": True, "answer": "ok"}), RuntimeError("boom")])
def test_broken_model_output_falls_back_to_the_official_text(kb, reply):
    def gen(prompt):
        if isinstance(reply, Exception):
            raise reply
        return reply
    r = knowledge.ask("What are the rules about withdrawing from a course?", generate=gen)
    assert r["found"] and r["mode"] == "extractive" and "withdraw" in r["answer"].lower() and HB23 in r["answer"]


def test_question_validation(kb):
    from app.services.errors import ValidationFailed
    with pytest.raises(ValidationFailed):
        courses.ask_giki("hi")


# ── Curriculum: prerequisites, semester plans, minors and electives from the imported official rows ──

@pytest.fixture
def curriculum(kb):
    sid = kb["ug25"]
    with db.tx() as cur:
        for code, title, cr in (("ZZ101", "Programming Basics", 3), ("ZZ201", "Data Structures", 3), ("ZZ202", "Digital Logic", 3)):
            cur.execute("INSERT INTO courses (course_code, title, credits, catalog_only, origin) VALUES (%s,%s,%s,true,'official')", (code, title, cr))
        cur.execute("""INSERT INTO course_sources (course_code, source_id, source_url, source_title, source_page, official_title, official_credits,
                       official_prereq_text, prereq_status, outcome) VALUES ('ZZ201',%s,%s,'Undergraduate Prospectus 2025',73,'Data Structures',3,'ZZ101','parsed','imported')""", (sid, UG25))
        cur.execute("INSERT INTO course_prerequisites (course_code, prereq_code) VALUES ('ZZ201','ZZ101')")
        cur.execute("""INSERT INTO academic_programs (code, name, source_id, source_url, source_page, plan_status)
                       VALUES ('ZZSE','BS Zeta Engineering',%s,%s,68,'parsed') RETURNING program_id""", (sid, UG25))
        pid = cur.fetchone()["program_id"]
        for sem, code, title, cr, pre, kind in ((3, "ZZ201", "Data Structures", 3, "ZZ101", "course"), (3, "ZZ202", "Digital Logic", 3, None, "course"),
                                                (5, None, "Technical Elective I", 3, None, "slot")):
            cur.execute("""INSERT INTO program_courses (program_id, semester, course_code, title, credit_hours, prereq_text, kind, source_page)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,69)""", (pid, sem, code, title, cr, pre, kind))
        cur.execute("""INSERT INTO degree_minors (minor_name, required_courses, required_credits, description, status, source_url, source_id, source_page,
                       offered_by, course_pool, requirements_stated) VALUES ('Zeta Management','',0,'Minor for engineers','official',%s,%s,271,
                       'School of Management Sciences','ZZ101,ZZ202',false)""", (UG25, sid))
    yield
    with db.tx() as cur:
        cur.execute("DELETE FROM course_prerequisites WHERE course_code LIKE 'ZZ%%'")
        cur.execute("DELETE FROM program_courses WHERE course_code LIKE 'ZZ%%' OR program_id IN (SELECT program_id FROM academic_programs WHERE code LIKE 'ZZ%%')")
        cur.execute("DELETE FROM course_sources WHERE course_code LIKE 'ZZ%%'")


def test_prerequisite_question_uses_the_official_course_record(kb, curriculum):
    r = courses.ask_giki("What are the prerequisites for ZZ201?")
    assert r["found"] and "ZZ101" in r["answer"] and f"{UG25}#page=73" in r["answer"]
    assert r["passages"][0]["kind"] == "curriculum"


def test_semester_plan_question_lists_the_official_rows(kb, curriculum):
    for q in ("Which courses are in the third semester of BS Zeta Engineering?", "zzse semester 3 courses"):
        r = courses.ask_giki(q)
        assert r["found"] and "ZZ201 Data Structures" in r["answer"] and "ZZ202 Digital Logic" in r["answer"], q
        assert "Technical Elective I" not in r["answer"]   # semester 5 is not mixed in
        assert f"{UG25}#page=69" in r["answer"]


def test_minor_and_elective_questions(kb, curriculum):
    m = courses.ask_giki("Which minors can engineering students take?")
    assert m["found"] and "Zeta Management" in m["answer"] and "does not state how many credits" in m["answer"]
    e = courses.ask_giki("What electives are in the BS Zeta Engineering degree plan?")
    assert e["found"] and "Technical Elective I" in e["answer"] and "semester 5" in e["answer"]


def test_unverified_descriptions_are_not_used(kb, curriculum):
    with db.tx() as cur:   # a description that the current official document does not print for this code (e.g. from a superseded edition)
        cur.execute("UPDATE courses SET description='Introduction to data structures and algorithms, arrays, stacks and queues.' WHERE course_code='ZZ202'")
        cur.execute("""INSERT INTO course_sources (course_code, source_id, source_url, source_page, official_title, official_credits, prereq_status, outcome)
                       VALUES ('ZZ202',%s,%s,74,'Digital Logic',3,'none','imported')""", (kb["ug25"], UG25))
    r = courses.ask_giki("Tell me about ZZ202")
    assert r["found"] and "Digital Logic" in r["answer"] and "arrays" not in r["answer"]


# ── Pure helpers ────────────────────────────────────────────

def test_link_cleaning_and_helpers():
    allowed = {HB23 + "#page=16"}
    md = f"[a]({HB23}#page=16) [b]({HB23}#page=99) [c](https://giki.edu.pk.evil.com/x) [d](javascript:alert(1))"
    out = answer.clean_links(md, allowed)
    assert f"[a]({HB23}#page=16)" in out and f"[b]({HB23}#page=99)" in out and "evil" not in out and "[c]" not in out
    assert answer.page_link(HB23, 16).endswith("#page=16") and answer.page_link("https://giki.edu.pk/academics/", 3) == "https://giki.edu.pk/academics/"
    assert answer.near_duplicate(X["handbook_add_drop"]["text"], X["handbook_add_drop"]["text"] + " Extra words here.")
    assert not answer.near_duplicate(X["handbook_add_drop"]["text"], X["handbook_curfew"]["text"])
    assert answer.wants_graduate("Can an MS student repeat a course?") and not answer.wants_graduate("BS add drop")


def test_identical_passages_keep_provenance_in_each_edition(kb):
    """Migration 012: the same passage may be stored for two editions (the global content-hash rule is gone)."""
    n = db.query_one("SELECT COUNT(*) AS n FROM knowledge_chunks WHERE content_hash=%s", (chunking.content_hash(X["handbook_add_drop"]["text"]),))["n"]
    assert n == 2
    cons = {r["d"] for r in db.query("SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conrelid='knowledge_chunks'::regclass AND contype='u'")}
    assert cons == {"UNIQUE (source_id, content_hash)"}


def test_ingest_reuses_vectors_of_identical_passages(kb, monkeypatch):
    from app.knowledge import crawler
    text = "<<PAGE 1>>\n" + X["handbook_withdraw"]["text"]
    with db.tx() as cur:
        cur.execute("UPDATE knowledge_chunks SET embedding=%s::vector WHERE content_hash=%s",
                    ("[" + ",".join(["0.01"] * 1536) + "]", chunking.content_hash(X["handbook_withdraw"]["text"])))

    class Fetch:
        def fetch(self, url, etag=None, last_modified=None):
            return crawler.Fetched(url=url, status=200, content=b"%PDF-test", content_type="application/pdf", etag=None, last_modified=None, not_modified=False)
    monkeypatch.setattr(crawler, "extract_pdf", lambda content: ("Student Handbook copy", text, 1))
    r = knowledge.ingest_url(Fetch(), BASE + "handbook-copy.pdf")
    assert r["result"] == "added" and r["new_chunks"] == 1
    row = db.query_one("SELECT embedding IS NOT NULL AS v FROM knowledge_chunks c JOIN knowledge_sources s USING (source_id) WHERE s.url=%s", (BASE + "handbook-copy.pdf",))
    assert row["v"]


# ── HTTP + assistant tool share the same answer ─────────────

def test_api_and_assistant_tool_return_the_same_answer(kb):
    from fastapi.testclient import TestClient
    import main
    from tests.conftest import PASSWORD
    c = TestClient(main.app, base_url="http://testserver")
    assert c.post("/api/courses/ask", json={"question": "What is the add/drop policy?"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "u2024405@giki.edu.pk", "password": PASSWORD}).status_code == 200
    web = c.post("/api/courses/ask", json={"question": "What is the add/drop policy?"}).json()
    assert web["found"] and web["sources"] and "first three weeks" in web["answer"]
    from app.agents import runtime
    from app.agents.tools import course_tools
    from app.services.actor import Actor
    tok = runtime.set_context(Actor("2024405", "student", frozenset(), "web", "Husnain"), "test-session")
    try:
        tool = course_tools.ask_giki_policy("What is the add/drop policy?")
    finally:
        runtime.reset_context(tok)
    assert tool["ok"] and tool["answer"] == web["answer"] and set(tool) == {"ok", "found", "answer", "sources"}


def test_fallback_never_drops_numbers_or_conditions():
    """The extractive answer may trim headings, never values: '2.00.' is a GPA, not a section number."""
    ev = [{"text": X["handbook_probation"]["text"], "label": "Student Handbook 2023-24", "link": HB23 + "#page=20", "kind": "document"}]
    out = answer.extractive("What is the minimum GPA to remain in good academic standing?", ev)
    assert "good academic standing is 2.00." in out
    add = answer.extractive("add drop policy", [{**ev[0], "text": X["handbook_add_drop"]["text"]}])
    assert ": Students who wish to add or drop" in add and "3.8.4" not in add   # glued section heading removed
    for sentence in answer._sentences(X["handbook_probation"]["text"]):
        assert sentence in re.sub(r"\s+", " ", X["handbook_probation"]["text"])   # sentences are verbatim substrings
