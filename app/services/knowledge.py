"""Official-GIKI knowledge base: refresh (crawl + chunk + embed), hybrid retrieval and source listing.

Only pages/documents hosted on giki.edu.pk are fetched or stored (crawler + database CHECK constraint). Updated documents replace
their own chunks inside one transaction, so refreshes never leave duplicate or stale knowledge behind.
"""
import json
import logging
import re
import threading
import time
from datetime import datetime

from app import db
from app.knowledge import answer, crawler, embeddings
from app.knowledge.chunking import chunk_document
from . import audit
from .actor import Actor
from .audit import op
from .errors import Conflict, ValidationFailed

logger = logging.getLogger("g_cortex.knowledge")

SEED_PAGES = [
    "https://giki.edu.pk/academics/", "https://giki.edu.pk/academics/academic-calendar/", "https://giki.edu.pk/academics/student-affairs/",
    "https://giki.edu.pk/academics/office-of-admission-examination/", "https://giki.edu.pk/academics/dsa/", "https://giki.edu.pk/policies/",
    "https://giki.edu.pk/fcse/fcs-undergraduate/", "https://giki.edu.pk/fcse/fcs-undergraduate/bs-cs/", "https://giki.edu.pk/fcse/fcs-undergraduate/bs-ai/",
    "https://giki.edu.pk/fcse/fcs-undergraduate/bs-ce/", "https://giki.edu.pk/fcse/fcs-undergraduate/bs-data-science/", "https://giki.edu.pk/fcse/fcs-graduate/",
    "https://giki.edu.pk/admissions/admissions-undergraduates/eligibility-criteria/", "https://giki.edu.pk/admissions/admissions-undergraduates/faqs/",
]
SEED_DOCS = [
    "https://giki.edu.pk/wp-content/uploads/2023/10/GIK-Institute-Student-Handbook-2023-24-General-Rules-Policies-and-Disicpline.pdf",
    "https://giki.edu.pk/wp-content/uploads/2021/10/UG_Prospectus_2021.pdf",
    "https://giki.edu.pk/wp-content/uploads/2021/10/Graduate_Prospectus.pdf",
    "https://giki.edu.pk/wp-content/uploads/2026/08/Academic-Calendar-2026-2027.pdf",
]
_DOC_ALLOW = re.compile(r"(handbook|prospectus|calendar|curricul|scheme|regulation|rules|ordinance|syllabus|academic)", re.I)
_DOC_DENY = re.compile(r"(newsletter|annual-report|tender|sdgiki|energy|waste|water|procurement|sustainab|bribery|transportation|equality)", re.I)
CATALOG_SOURCE = re.compile(r"UG_Prospectus", re.I)

_running = threading.Lock()
# ── Refresh pipeline ────────────────────────────────────────

def _discover(fetcher, seeds: list[str]) -> list[str]:
    """Seed pages -> linked official documents that look like policy/curriculum material (never other domains)."""
    docs: list[str] = []
    for u in seeds:
        try:
            f = fetcher.fetch(u)
        except crawler.NotAllowed:
            continue
        if f.status != 200 or not f.content:
            continue
        for l in crawler.extract_html(f.content)[2]:
            n = crawler.normalise(l, u)
            if n.lower().endswith(".pdf") and crawler.is_official_url(n) and _DOC_ALLOW.search(n) and not _DOC_DENY.search(n):
                docs.append(n)
    return docs


def _upsert_source(cur, url, **f):
    cols = ["url"] + list(f)
    cur.execute(f"""INSERT INTO knowledge_sources ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})
                    ON CONFLICT (url) DO UPDATE SET {','.join(f'{k}=EXCLUDED.{k}' for k in f)} RETURNING source_id""", [url, *f.values()])
    return cur.fetchone()["source_id"]


def ingest_url(fetcher, url: str, force: bool = False) -> dict:
    url = crawler.normalise(url)
    prior = db.query_one("SELECT source_id, content_hash, etag, last_modified, status FROM knowledge_sources WHERE url=%s", (url,))
    try:
        f = fetcher.fetch(url, None if force or not prior else prior["etag"], None if force or not prior else prior["last_modified"])
    except crawler.NotAllowed as exc:
        with db.tx() as cur:
            _upsert_source(cur, url, doc_type="pdf" if url.lower().endswith(".pdf") else "page", status="failed", error=str(exc)[:300], last_checked_at=datetime.now()) if crawler.is_official_url(url) else None
        return {"url": url, "result": "refused", "reason": str(exc)}
    except Exception as exc:                          # network trouble must not wipe existing knowledge
        return {"url": url, "result": "error", "reason": f"{type(exc).__name__}: {exc}"[:200]}
    doc_type = "pdf" if (f.content_type == "application/pdf" or url.lower().endswith(".pdf")) else "page"
    if f.not_modified:
        with db.tx() as cur:
            cur.execute("UPDATE knowledge_sources SET last_checked_at=now(), status='active', error=NULL WHERE url=%s", (url,))
        return {"url": url, "result": "unchanged"}
    if f.status != 200 or not f.content:
        with db.tx() as cur:
            _upsert_source(cur, url, doc_type=doc_type, http_status=f.status, status="failed" if not prior else "active",
                           error=f"HTTP {f.status}", last_checked_at=datetime.now())
        return {"url": url, "result": "http_error", "status": f.status}
    import hashlib
    h = hashlib.sha256(f.content).hexdigest()
    if prior and prior["content_hash"] == h and not force:
        with db.tx() as cur:
            cur.execute("UPDATE knowledge_sources SET last_checked_at=now(), status='active', error=NULL, etag=%s, last_modified=%s WHERE url=%s", (f.etag, f.last_modified, url))
        return {"url": url, "result": "unchanged"}
    if doc_type == "pdf":
        title, text, pages = crawler.extract_pdf(f.content)
        title = crawler.humanise_title(url, title)
    else:
        title, text, _ = crawler.extract_html(f.content)
        pages = None
    chunks = chunk_document(text)
    if not chunks:
        with db.tx() as cur:
            _upsert_source(cur, url, doc_type=doc_type, http_status=200, status="failed", error="no extractable text", last_checked_at=datetime.now())
        return {"url": url, "result": "no_text"}
    added = removed = 0                                   # vectors are back-filled in committed batches (resumable, rate-limit friendly)
    with db.tx() as cur:
        sid = _upsert_source(cur, url, title=title, doc_type=doc_type, content_hash=h, etag=f.etag, last_modified=f.last_modified, http_status=200, byte_size=len(f.content),
                             page_count=pages, status="active", error=None, fetched_at=datetime.now(), last_checked_at=datetime.now(), full_text=text if doc_type == "pdf" else text[:200000])
        keep = [c["content_hash"] for c in chunks]
        cur.execute("DELETE FROM knowledge_chunks WHERE source_id=%s AND NOT (content_hash = ANY(%s))", (sid, keep))
        removed = cur.rowcount
        cur.execute("SELECT content_hash FROM knowledge_chunks WHERE source_id=%s", (sid,))
        existing = {r["content_hash"] for r in cur.fetchall()}
        for idx, c in enumerate(chunks):
            if c["content_hash"] in existing:
                cur.execute("UPDATE knowledge_chunks SET chunk_index=%s, section=%s, page_from=%s WHERE content_hash=%s AND source_id=%s",
                            (idx, c["section"], c["page_from"], c["content_hash"], sid))
            else:
                # the same passage in another edition keeps its own row (provenance); its vector is reused instead of re-embedded
                cur.execute("""INSERT INTO knowledge_chunks (source_id, chunk_index, section, page_from, content, content_hash, embedding)
                               VALUES (%s,%s,%s,%s,%s,%s,(SELECT embedding FROM knowledge_chunks WHERE content_hash=%s AND embedding IS NOT NULL LIMIT 1))
                               ON CONFLICT (source_id, content_hash) DO NOTHING""",
                            (sid, idx, c["section"], c["page_from"], c["content"], c["content_hash"], c["content_hash"]))
                added += cur.rowcount
    return {"url": url, "result": "updated" if prior else "added", "source_id": sid, "chunks": len(chunks), "new_chunks": added, "removed_chunks": removed}


def backfill_embeddings(limit: int = 5000, batch: int = 50) -> int:
    """Embed chunks that have no vector yet, committing after every batch so progress survives crashes/rate limits."""
    done = 0
    while done < limit:
        rows = db.query("SELECT chunk_id, content FROM knowledge_chunks WHERE embedding IS NULL ORDER BY chunk_id LIMIT %s", (batch,))
        if not rows:
            break
        vecs = embeddings.embed([r["content"] for r in rows], batch=batch)
        ok = [(r, v) for r, v in zip(rows, vecs) if v]
        if not ok:
            break                                   # the service refused this batch (quota); full-text search still works, next refresh resumes
        with db.tx() as cur:
            for r, v in ok:
                cur.execute("UPDATE knowledge_chunks SET embedding=%s::vector WHERE chunk_id=%s", (embeddings.to_pg(v), r["chunk_id"]))
        done += len(ok)
    return done


def refresh(actor: Actor | None = None, urls: list[str] | None = None, force: bool = False, import_courses: bool = True, delay: float = crawler.MIN_DELAY) -> dict:
    """Crawl the configured official seeds (or the given official URLs), update chunks, backfill embeddings, then re-run the course import."""
    if actor is not None:
        actor.require_scope("academic")
    if not _running.acquire(blocking=False):
        raise Conflict("A refresh is already running.")
    run_id = None
    try:
        with db.tx() as cur:
            cur.execute("INSERT INTO knowledge_runs (started_by) VALUES (%s) RETURNING run_id", (getattr(actor, "user_id", "SYSTEM"),))
            run_id = cur.fetchone()["run_id"]
        for u in urls or []:
            if not crawler.is_official_url(u):
                raise ValidationFailed(f"Only pages on giki.edu.pk may be refreshed: {u}")
        fetcher = crawler.OfficialFetcher(delay=delay)
        targets = list(dict.fromkeys(urls or (SEED_DOCS + SEED_PAGES + _discover(fetcher, SEED_PAGES))))
        results = [ingest_url(fetcher, u, force) for u in targets]
        backfilled = backfill_embeddings()
        courses_summary = None
        if import_courses:
            from . import catalog_import
            courses_summary = catalog_import.import_from_sources(actor)
        summary = {"sources": len(results), "added": sum(r["result"] == "added" for r in results), "updated": sum(r["result"] == "updated" for r in results),
                   "unchanged": sum(r["result"] == "unchanged" for r in results), "failed": [r for r in results if r["result"] not in ("added", "updated", "unchanged")],
                   "new_chunks": sum(r.get("new_chunks", 0) for r in results), "embeddings_backfilled": backfilled, "http_requests": fetcher.requests_made, "courses": courses_summary}
        with db.tx() as cur:
            cur.execute("UPDATE knowledge_runs SET status='done', finished_at=now(), summary=%s WHERE run_id=%s", (json.dumps(summary, default=str), run_id))
            audit.log(cur, actor or Actor("SYSTEM", "admin", frozenset({"super"}), "system"), "knowledge.refresh", "knowledge", run_id, detail={k: v for k, v in summary.items() if k != "failed"})
        return {"run_id": run_id, **summary}
    except Exception as exc:
        if run_id:
            with db.tx() as cur:
                cur.execute("UPDATE knowledge_runs SET status='failed', finished_at=now(), summary=%s WHERE run_id=%s", (json.dumps({"error": str(exc)[:300]}), run_id))
        raise
    finally:
        _running.release()


def start_refresh_async(actor: Actor, force: bool = False) -> dict:
    actor.require_scope("academic")
    if _running.locked():
        raise Conflict("A refresh is already running.")
    threading.Thread(target=lambda: _safe(refresh, actor, None, force), daemon=True).start()
    return {"started": True}


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception:
        logger.exception("background refresh failed")


def status(actor: Actor) -> dict:
    actor.require_scope("academic")
    return {"running": _running.locked(),
            "totals": db.query_one("""SELECT (SELECT COUNT(*) FROM knowledge_sources WHERE status='active') AS sources, (SELECT COUNT(*) FROM knowledge_chunks) AS chunks,
                                            (SELECT COUNT(*) FROM knowledge_chunks WHERE embedding IS NOT NULL) AS embedded,
                                            (SELECT COUNT(*) FROM course_sources) AS courses_with_source, (SELECT COUNT(*) FROM course_import_flags WHERE status='open') AS open_flags"""),
            "last_run": db.query_one("SELECT run_id, started_at, finished_at, status, summary FROM knowledge_runs ORDER BY run_id DESC LIMIT 1")}


def list_sources(actor: Actor | None = None) -> list[dict]:
    return db.query("""SELECT s.source_id, s.url, s.title, s.doc_type, s.status, s.error, s.page_count, s.fetched_at, s.last_checked_at, s.series, s.version_label, s.published_at, s.superseded_by,
                              (SELECT COUNT(*) FROM knowledge_chunks c WHERE c.source_id=s.source_id AND c.embedding IS NOT NULL) AS embedded,
                              (SELECT COUNT(*) FROM knowledge_chunks c WHERE c.source_id=s.source_id) AS chunks FROM knowledge_sources s ORDER BY s.doc_type DESC, s.title""")




# ── Retrieval (hybrid: pgvector cosine + full-text) and Ask GIKI ──

MIN_VECTOR_SIM = 0.62          # semantic floor for chunks that have a vector
MIN_FTS_RANK = 0.04            # text-match floor for chunks without a vector (or when the query cannot be embedded)
MIN_TEXT_COVERAGE = 0.5        # ...and such chunks must contain at least half of the question's content words
RESCUE_VECTOR_SIM = 0.55       # a vector match slightly under the floor survives only with strong word coverage
RESCUE_COVERAGE = 0.6
RELATIVE_CUTOFF = 0.8          # passages far weaker than the best one are not used as evidence
MAX_PER_SOURCE = 3
_CANDIDATE_SQL = """SELECT c.chunk_id, c.source_id, c.section, c.page_from, c.content, (c.embedding IS NOT NULL) AS has_vec,
                           ts_rank_cd(c.tsv, to_tsquery('english', %(tsq)s)) AS rank, {sim} AS sim
                    FROM knowledge_chunks c JOIN knowledge_sources s USING (source_id)
                    WHERE s.status = 'active' AND {where} ORDER BY {order} LIMIT {limit}"""


def _candidates(terms: list[str], qvec: list[float] | None) -> list[dict]:
    p = {"tsq": " | ".join(terms)}
    sim = "NULL::float"
    if qvec:
        p["v"] = embeddings.to_pg(qvec)
        sim = "CASE WHEN c.embedding IS NULL THEN NULL ELSE 1 - (c.embedding <=> %(v)s::vector) END"
    rows = {r["chunk_id"]: r for r in db.query(_CANDIDATE_SQL.format(sim=sim, where="c.tsv @@ to_tsquery('english', %(tsq)s)", order="rank DESC", limit=30), p)}
    if qvec:
        for r in db.query(_CANDIDATE_SQL.format(sim=sim, where="c.embedding IS NOT NULL", order="c.embedding <=> %(v)s::vector", limit=15), p):
            rows.setdefault(r["chunk_id"], r)
    return list(rows.values())


def _sources(ids) -> dict[int, dict]:
    if not ids:
        return {}
    rows = db.query("""SELECT source_id, url, title, series, version_label, published_at, fetched_at, doc_type FROM knowledge_sources
                       WHERE source_id = ANY(%s)""", (list(ids),))
    return {r["source_id"]: dict(r) for r in rows if crawler.is_official_url(r["url"])}


def _passage(src: dict, *, text, page, section, score, sim, fts, kind="document") -> dict:
    return {"text": text, "section": section, "page": page, "source_url": src["url"], "source_title": src["title"],
            "label": answer.label(src["title"], src.get("series"), src.get("version_label"), src["url"]),
            "link": answer.page_link(src["url"], page), "edition": src.get("version_label"), "kind": kind,
            "retrieved_at": src["fetched_at"].date().isoformat() if src.get("fetched_at") else None,
            "relevance": round(score, 3), "similarity": round(sim or 0.0, 3), "text_match": round(fts or 0.0, 3)}


def _document_evidence(question: str, terms: list[str]) -> list[dict]:
    qvec = embeddings.embed([question], task="RETRIEVAL_QUERY", retries=2)[0]
    rows = _candidates(terms, qvec)
    srcs = _sources({r["source_id"] for r in rows})
    grad_ok = answer.wants_graduate(question)
    newest = {}                                                   # newest active edition per document series
    for s in srcs.values():
        if s["series"]:
            newest[s["series"]] = max(newest.get(s["series"], ""), s["version_label"] or "")
    scored = []
    for r in rows:
        src = srcs.get(r["source_id"])
        if not src:
            continue
        sim, fts = (float(r["sim"]) if r["sim"] is not None else None), float(r["rank"] or 0)
        cov = answer.coverage(terms, r["content"])
        if sim is not None:
            # matched words but not the meaning (e.g. a staff biography) is dropped; a long chunk that mixes topics may sit just
            # below the semantic floor, so it is kept only when it also contains most of the question's words
            if sim < MIN_VECTOR_SIM and not (sim >= RESCUE_VECTOR_SIM and cov >= RESCUE_COVERAGE and fts >= MIN_FTS_RANK):
                continue
            score = sim + 0.15 * cov + 0.05 * min(fts, 1.0)
        else:
            if fts < MIN_FTS_RANK or cov < MIN_TEXT_COVERAGE:
                continue
            score = 0.45 + 0.3 * cov + 0.05 * min(fts, 1.0)
        # applicability and authority: the student's own level, the newest edition, documents over web pages
        if answer.is_graduate_source(src["title"], src["url"]) and not grad_ok:
            score *= 0.8
        if src["series"] and (src["version_label"] or "") < newest.get(src["series"], ""):
            score *= 0.9
        if src["doc_type"] != "pdf":
            score *= 0.95
        scored.append(_passage(src, text=r["content"], page=r["page_from"], section=r["section"], score=score, sim=sim, fts=fts))
    scored.sort(key=lambda p: -p["relevance"])
    if scored:
        floor = scored[0]["relevance"] * RELATIVE_CUTOFF
        scored = [p for p in scored if p["relevance"] >= floor]
    return scored


# Structured evidence: the semester-wise plans, prerequisites and minors imported from the official prospectus answer
# curriculum questions far more reliably than table fragments of the PDF text.
_CODE = re.compile(r"\b([A-Za-z]{2,4})\s?-?(\d{3})(L?)\b")
_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8}
_SEMESTER = re.compile(r"\b(?:(first|second|third|fourth|fifth|sixth|seventh|eighth|[1-8])(?:st|nd|rd|th)?\s+semester|semester\s*(?:no\.?\s*)?([1-8])(?!\d))", re.I)
_PLAN_WORDS = re.compile(r"\b(semester|curriculum|degree plan|study plan|elective|electives|courses? (?:in|of|for)|scheme of studies)\b", re.I)
_MINOR = re.compile(r"\bminors?\b", re.I)


def _official_source(cur_source_id: int) -> dict | None:
    return _sources([cur_source_id]).get(cur_source_id)


def _described_in_active_document(code: str, snippet: str) -> bool:
    """True only when a current official document prints this description right after this course's code
    (a description inherited from a superseded edition, where the code meant another course, is rejected)."""
    words = re.findall(r"[a-z0-9]+", snippet.lower())[:10]
    if len(words) < 5:
        return False
    pattern = r"\m" + re.escape(code.lower()) + r"\M[^<]{0,220}?" + r"[^a-z0-9]+".join(map(re.escape, words))
    return db.query_one("""SELECT 1 AS ok FROM knowledge_sources WHERE status='active' AND full_text IS NOT NULL
                           AND lower(full_text) ~ %s LIMIT 1""", (pattern,)) is not None


def description_is_current(code: str, description: str) -> bool:
    return _described_in_active_document(code, re.sub(r"\s+", " ", description or "").strip()[:80])


def _course_evidence(codes: list[str]) -> list[dict]:
    out = []
    rows = db.query("""SELECT c.course_code, c.description, c.origin, cs.official_title, cs.official_credits, cs.official_prereq_text, cs.prereq_status,
                              cs.source_id, cs.source_page,
                              ARRAY(SELECT p.prereq_code FROM course_prerequisites p WHERE p.course_code=c.course_code ORDER BY 1) AS linked
                       FROM courses c JOIN course_sources cs USING (course_code) WHERE c.course_code = ANY(%s)""", (codes,))
    for r in rows:
        src = _official_source(r["source_id"])
        if not src:
            continue
        variants = db.query("""SELECT ap.code, pc.prereq_text FROM program_courses pc JOIN academic_programs ap USING (program_id)
                               WHERE pc.course_code=%s ORDER BY ap.code""", (r["course_code"],))
        listed = {(v["prereq_text"] or "").strip() for v in variants} - {""}
        if r["linked"]:
            prereq = "Prerequisite: " + ", ".join(r["linked"]) + "."
        elif r["prereq_status"] == "ambiguous" and r["official_prereq_text"]:
            prereq = f"The prospectus lists the prerequisite as “{r['official_prereq_text']}”."
        elif r["official_prereq_text"]:
            prereq = f"Prerequisite listed: {r['official_prereq_text']}."
        else:
            prereq = "No prerequisite is listed."
        if len(listed) > 1:
            by = "; ".join(f"{v['code']}: {v['prereq_text']}" for v in variants if v["prereq_text"])
            prereq += f" Degree plans list different prerequisites ({by})."
        elif listed and any(not v["prereq_text"] for v in variants):
            prereq += " Some degree plans list no prerequisite for it."
        text = f"{r['course_code']} {r['official_title']} ({r['official_credits']} credit hours). {prereq}"
        desc = re.sub(r"\s+", " ", r["description"] or "").strip()
        if r["origin"] == "official" and desc and _described_in_active_document(r["course_code"], desc[:80]):
            text += " " + desc[:400]          # only a description still printed in a current official document (not a superseded edition)
        out.append(_passage(src, text=text, page=r["source_page"], section="Course details", score=1.0, sim=None, fts=None, kind="curriculum"))
    return out


def _programme(question: str) -> dict | None:
    q = re.sub(r"\bbs\s*[-.]?\s*(ai|ce|cs|cys|ds|se|ee|mse|che|me|cv|ms)\b", r"bs\1", question.lower())
    best = None
    for p in db.query("SELECT program_id, code, name, source_id, source_page, plan_status FROM academic_programs WHERE status='active'"):
        name = p["name"].lower()
        aliases = {p["code"].lower(), name, re.sub(r"^bs\s+", "", name)}
        hit = max((len(a) for a in aliases if re.search(r"\b" + re.escape(a) + r"\b", q)), default=0)
        if hit and (best is None or hit > best[0]):
            best = (hit, dict(p))
    return best[1] if best else None


def _plan_line(r: dict) -> str:
    bits = [f"{r['credit_hours']} CH"] if r["credit_hours"] is not None else []
    if r["prereq_text"]:
        bits.append(f"prerequisite {r['prereq_text']}")
    name = f"{r['course_code']} {r['title']}" if r["course_code"] else r["title"]
    return f"{name} ({', '.join(bits)})" if bits else name


def _plan_evidence(question: str) -> list[dict]:
    prog = _programme(question) if _PLAN_WORDS.search(question) else None
    if not prog:
        return []
    src = _official_source(prog["source_id"])
    if not src:
        return []
    caveat = " Some rows of this programme's table are still being checked, so confirm with the department." if prog["plan_status"] == "needs_review" else ""
    m = _SEMESTER.search(question)
    if m:
        sem = int(m.group(2) or (_ORDINAL.get(m.group(1).lower()) if not m.group(1).isdigit() else m.group(1)))
        rows = db.query("""SELECT pc.*, t.name AS track FROM program_courses pc LEFT JOIN program_tracks t USING (track_id)
                           WHERE pc.program_id=%s AND pc.semester=%s ORDER BY t.name NULLS FIRST, pc.id""", (prog["program_id"], sem))
        if not rows:
            return []
        groups: dict[str | None, list[str]] = {}
        for r in rows:
            groups.setdefault(r["track"], []).append(_plan_line(r))
        parts = []
        for track, lines in groups.items():
            parts.append(("" if track is None else f"{track} track: ") + "; ".join(lines))
        total = sum(r["credit_hours"] or 0 for r in rows if r["track"] is None)
        text = f"{prog['name']}, semester {sem}: " + " | ".join(parts) + (f". Common courses total {total} credit hours." if total else ".") + caveat
        page = min((r["source_page"] for r in rows if r["source_page"]), default=prog["source_page"])
        return [_passage(src, text=text, page=page, section=f"{prog['name']} degree plan", score=1.0, sim=None, fts=None, kind="curriculum")]
    if re.search(r"\belectives?\b", question, re.I):
        rows = db.query("""SELECT pc.*, t.name AS track FROM program_courses pc LEFT JOIN program_tracks t USING (track_id)
                           WHERE pc.program_id=%s AND (pc.kind='slot' OR pc.title ILIKE '%%elective%%') ORDER BY pc.semester, pc.id""", (prog["program_id"],))
        if not rows:
            return []
        text = (f"{prog['name']} elective slots in the degree plan: "
                + "; ".join(f"semester {r['semester']}: {r['title']} ({r['credit_hours']} CH)" for r in rows) + "." + caveat)
        page = min((r["source_page"] for r in rows if r["source_page"]), default=prog["source_page"])
        return [_passage(src, text=text, page=page, section=f"{prog['name']} degree plan", score=0.9, sim=None, fts=None, kind="curriculum")]
    return []


def _minor_evidence(question: str) -> list[dict]:
    if not _MINOR.search(question):
        return []
    out = []
    for m in db.query("""SELECT minor_name, description, offered_by, course_pool, requirements_stated, required_credits, source_id, source_page
                         FROM degree_minors WHERE status='official' AND source_id IS NOT NULL ORDER BY minor_name"""):
        src = _official_source(m["source_id"])
        if not src:
            continue
        pool = m["course_pool"] if isinstance(m["course_pool"], list) else [c for c in re.split(r"[,\s]+", str(m["course_pool"] or "")) if c]
        text = f"Minor in {m['minor_name']}" + (f" (offered by the {m['offered_by']})" if m["offered_by"] else "") + "."
        if pool:
            text += " Courses listed for it: " + ", ".join(pool) + "."
        text += (f" Required credits: {m['required_credits']}." if m["requirements_stated"] and m["required_credits"]
                 else " The prospectus does not state how many credits or courses complete the minor.")
        out.append(_passage(src, text=text, page=m["source_page"], section="Minors", score=0.95, sim=None, fts=None, kind="curriculum"))
    return out


def _structured_evidence(question: str) -> list[dict]:
    codes = list(dict.fromkeys(f"{a.upper()}{n}{l.upper()}" for a, n, l in _CODE.findall(question)))
    out = _course_evidence(codes) if codes else []
    return out + _plan_evidence(question) + _minor_evidence(question)


def search(question: str, k: int = 4) -> list[dict]:
    """Ranked, de-duplicated official evidence: structured curriculum facts first, then document passages (at most k)."""
    question = (question or "").strip()
    terms = answer.query_terms(question)
    if not terms:
        return []
    ranked = _structured_evidence(question) + _document_evidence(question, terms)
    chosen: list[dict] = []
    per_source: dict[str, int] = {}
    for p in ranked:
        if per_source.get(p["source_url"], 0) >= MAX_PER_SOURCE:
            continue
        if any(answer.near_duplicate(p["text"], q["text"]) for q in chosen):
            continue                                              # the same rule restated in another document/edition
        chosen.append(p)
        per_source[p["source_url"]] = per_source.get(p["source_url"], 0) + 1
        if len(chosen) >= max(1, min(k, 8)):
            break
    return chosen


_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_SECONDS = 600


def _not_found(question: str) -> dict:
    return {"question": question, "found": False, "status": "not_found", "answer": answer.NOT_FOUND, "sources": [], "passages": [],
            "source": "official GIKI documents (giki.edu.pk)"}


def ask(question: str, limit: int = 4, generate=None) -> dict:
    """Ask GIKI: ONE consolidated answer grounded in official giki.edu.pk evidence, with discreet inline links.

    `passages` keeps the full evidence (document, page, URL) for traceability; the answer itself carries no source lists."""
    question = (question or "").strip()
    if len(question) < 3:
        raise ValidationFailed("Please enter a question of at least 3 characters.")
    evidence = search(question, max(limit, 6))
    if not evidence:
        return _not_found(question)
    key = (question.lower(), tuple((e["source_url"], e["page"], e["text"][:80]) for e in evidence))
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_SECONDS and generate is None:
        return hit[1]
    composed = answer.synthesize(question, evidence, generate or answer.gemini_generate)
    if composed is not None and not composed["found"]:
        return _not_found(question)
    if composed is None:
        composed = {"answer": answer.extractive(question, evidence), "used": [0], "mode": "extractive"}
    used = [evidence[i] for i in composed["used"]]
    sources, seen = [], set()
    for e in used:
        if e["link"] not in seen:
            seen.add(e["link"])
            sources.append({"label": e["label"], "url": e["source_url"], "link": e["link"], "page": e["page"]})
    result = {"question": question, "found": True, "status": "answered", "answer": composed["answer"], "sources": sources[:3],
              "passages": used + [e for e in evidence if e not in used][:max(0, limit - len(used))],
              "mode": composed.get("mode", "synthesized"), "source": "official GIKI documents (giki.edu.pk)"}
    if result["mode"] == "synthesized":                         # a fallback answer is not cached: the model may be back next time
        if len(_CACHE) > 200:
            _CACHE.clear()
        _CACHE[key] = (time.monotonic(), result)
    return result
