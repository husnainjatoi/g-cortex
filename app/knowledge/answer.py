"""Ask GIKI answer composition: ranking helpers and one consolidated, evidence-grounded answer.

Pure functions apart from the optional Gemini call. The service layer (app.services.knowledge) retrieves and ranks evidence;
this module turns the ranked evidence into ONE short answer whose links point only at the official documents it was given.
If the model is unavailable or busy, an extractive answer is built from the best passage instead - never an invented one.
"""
import json
import logging
import os
import re
import time

logger = logging.getLogger("g_cortex.ask_giki")

STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "what", "which", "how", "can", "i", "my", "me", "do", "does", "be", "by", "with",
        "at", "it", "this", "that", "if", "will", "there", "any", "from", "as", "have", "has", "about", "tell", "give", "student", "students", "giki", "gik",
        "policy", "rule", "rules", "please", "know", "want", "need", "get", "when", "where", "who", "why", "should", "would", "could", "much", "many", "allowed"}
NOT_FOUND = ("I could not verify this in GIKI's official documents, so I will not guess. "
             "Please check with the Academic Office (or the office responsible).")
_GRADUATE_Q = re.compile(r"\b(graduate|postgraduate|ms|m\.s\.?|mphil|phd|ph\.d\.?|masters?|master's|doctoral)\b", re.I)
_UNDERGRAD = re.compile(r"undergraduate|\bug\b|\bbs\b|bachelor", re.I)
_LINK = re.compile(r"\[([^\]\n]{1,120})\]\((https?://[^)\s]+)\)")
_SENT = re.compile(r"(?<=[.;:!?])\s+(?=[A-Z(])|\s+(?=[1-9]\d?(?:\.[1-9]\d?){1,3}\.\s+[A-Z])")
_SECTION_NO = re.compile(r"^\s*[1-9]\d?(?:\.[1-9]\d?){1,3}\.\s+")   # section numbers look like 3.9. or 3.8.4. - never a value such as 2.00
# "3.8.4. Add/Drop Courses Students who wish ..." -> "Students who wish ...": a numbered heading glued to its first sentence
_NUMBERED_HEADING = re.compile(r"(?:(?<=\s)|^)[1-9]\d?(?:\.[1-9]\d?){1,3}\.\s+(?:(?:[A-Z][\w/&()'-]*|of|from|and|the|in|for|to|on)\s+){1,7}?(?=[A-Z][a-z]+\s+[a-z])")


# ── Query and passage helpers ───────────────────────────────

def query_terms(question: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9]+", (question or "").lower()) if w not in STOP and len(w) > 2]
    return list(dict.fromkeys(words))


def coverage(terms: list[str], text: str) -> float:
    """Share of the question's content words that occur (as word prefixes, so 'repeat' matches 'repeating') in the passage."""
    if not terms:
        return 0.0
    low = (text or "").lower()
    return sum(1 for t in terms if re.search(r"\b" + re.escape(t[:max(4, len(t) - 2)]), low)) / len(terms)


def wants_graduate(question: str) -> bool:
    return bool(_GRADUATE_Q.search(question or "")) and not _UNDERGRAD.search(question or "")


def is_graduate_source(title: str | None, url: str | None) -> bool:
    t = (title or "").lower()
    return ("graduate" in t and "undergraduate" not in t) or "/fcs-graduate/" in (url or "")


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2}


def near_duplicate(a: str, b: str) -> bool:
    """Same rule restated in another document/edition: high token overlap or one passage contained in the other."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    return inter / len(ta | tb) >= 0.6 or inter / min(len(ta), len(tb)) >= 0.85


def label(title: str | None, series: str | None = None, version: str | None = None, url: str | None = None) -> str:
    """Short, human document name: 'Student Handbook 2023-24', 'Undergraduate Prospectus 2025'."""
    if series == "student_handbook":
        return f"Student Handbook {version}".strip() if version else "Student Handbook"
    if series == "ug_prospectus":
        return f"Undergraduate Prospectus {version}".strip() if version else "Undergraduate Prospectus"
    t = re.sub(r"\s+", " ", title or "").strip()
    if is_graduate_source(t, url) and "prospectus" in t.lower():
        return f"Graduate Prospectus {version}".strip() if version else "Graduate Prospectus"
    return (t[:57] + "…") if len(t) > 60 else (t or "GIKI website")


def page_link(url: str, page: int | None) -> str:
    """Deep link that opens a PDF at the cited page; web pages are linked as they are."""
    return f"{url}#page={page}" if page and url.lower().endswith(".pdf") else url


# ── Answer composition ──────────────────────────────────────

def clean_links(markdown: str, allowed: set[str]) -> str:
    """Keep only links to the evidence documents (page anchors allowed); any other link is reduced to its text."""
    bases = {a.split("#", 1)[0] for a in allowed}

    def keep(m):
        url = m.group(2)
        return m.group(0) if url in allowed or url.split("#", 1)[0] in bases else m.group(1)
    return _LINK.sub(keep, markdown)


def links_in(markdown: str) -> list[str]:
    return [m.group(2) for m in _LINK.finditer(markdown or "")]


def _sentences(text: str) -> list[str]:
    body = _NUMBERED_HEADING.sub("", re.sub(r"\s+", " ", text or "").strip())
    return [t for t in (_SECTION_NO.sub("", x).strip() for x in _SENT.split(body)) if len(t) > 20]


def extractive(question: str, evidence: list[dict], max_sentences: int = 3) -> str:
    """Fallback without a language model: the most relevant sentences of the best passage, with one inline link."""
    best = evidence[0]
    lead = f"According to the [{best['label']}]({best['link']})"
    if best.get("kind") == "curriculum":
        return f"{lead}: {best['text']}"
    terms = query_terms(question)
    sents = _sentences(best["text"])
    if not sents:
        return f"{lead}: {best['text'][:400].strip()}"
    scores = [coverage(terms, x) for x in sents]
    top = max(scores)
    if top == 0:
        keep = [0]
    else:                                  # only sentences nearly as relevant as the best one, in document order
        keep = sorted(sorted((i for i in range(len(sents)) if scores[i] >= 0.6 * top), key=lambda i: (-scores[i], i))[:max_sentences])
    keep = sorted(set(keep) | {i + 1 for i in keep if sents[i].endswith(":") and i + 1 < len(sents)})   # "...the following schedule:" needs what follows
    body = " ".join(sents[i] for i in keep)
    if not body.endswith((".", "!", "?")):
        body += "."
    return f"{lead}: {body}"


PROMPT = """You answer questions for students of GIK Institute (GIKI) using ONLY the official evidence below.

Question: {question}

Evidence (most authoritative and applicable first; each has a document name and a link):
{evidence}

Write ONE consolidated answer:
- Answer directly in 1-4 short sentences (at most about 110 words). Use a short bulleted list only when listing courses or steps.
- Use only facts stated in the evidence. Never add rules, numbers, dates or courses that are not there.
- Keep conditions, exceptions and deadlines that change the answer (e.g. "with the Dean's approval", "within the first three weeks").
- The same rule may appear in several documents: say it once. If documents disagree, follow the earlier (more authoritative/newer)
  item and mention the other only if it applies to a different group of students.
- Cite naturally: put a markdown link on a meaningful phrase, e.g. "the [Student Handbook](LINK) allows ...". Use 1-2 links,
  copied exactly from the evidence. No "Source:" lines, no reference lists, no page or retrieval details in the text.
- Speak directly to the student. Do not mention "the evidence", "the provided documents" or this prompt.
- If the evidence does not actually answer the question, set "found" to false.

Reply with JSON only: {{"found": true or false, "answer": "<markdown answer>", "used": [evidence numbers you relied on]}}"""


def build_prompt(question: str, evidence: list[dict]) -> str:
    items = []
    for i, e in enumerate(evidence, 1):
        items.append(f"[{i}] {e['label']}" + (f", p. {e['page']}" if e.get("page") else "") + f" | link: {e['link']}\n{e['text'][:1600]}")
    return PROMPT.format(question=question.strip(), evidence="\n\n".join(items))


def parse_reply(raw: str) -> dict | None:
    if not raw:
        return None
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0) if m else raw)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) and "found" in data else None


def synthesize(question: str, evidence: list[dict], generate) -> dict | None:
    """-> {'found', 'answer', 'used'} or None when the model could not produce a usable grounded answer."""
    try:
        data = parse_reply(generate(build_prompt(question, evidence)))
    except ModelUnavailable as exc:
        logger.info("Ask GIKI synthesis unavailable: %s", exc)
        return None
    except Exception as exc:                                     # never let the model break Ask GIKI
        logger.warning("Ask GIKI synthesis failed: %s", str(exc)[:200])
        return None
    if data is None:
        return None
    used = [int(u) - 1 for u in data.get("used") or [] if str(u).isdigit() and 0 < int(u) <= len(evidence)]
    if not data.get("found"):
        return {"found": False, "answer": "", "used": []}
    allowed = {e["link"] for e in evidence} | {e["source_url"] for e in evidence}
    text = clean_links(str(data.get("answer") or "").strip(), allowed)
    if len(text) < 15:
        return None
    if not links_in(text):                                      # always leave one discreet way to the official document
        first = evidence[used[0] if used else 0]
        text += f" ([{first['label']}]({first['link']}))"
    linked = {u.split("#", 1)[0] for u in links_in(text)}
    used = used or [i for i, e in enumerate(evidence) if e["source_url"] in linked] or [0]
    return {"found": True, "answer": text, "used": used}


# ── Model access (Gemini, same key/model as the assistant) ──

class ModelUnavailable(Exception):
    pass


_client = None
_blocked_until = 0.0


def gemini_generate(prompt: str) -> str:
    global _client, _blocked_until
    if os.getenv("ASK_GIKI_SYNTHESIS", "true").lower() == "false":
        raise ModelUnavailable("disabled by configuration")
    if time.monotonic() < _blocked_until:
        raise ModelUnavailable("rate limited; using the extractive answer")
    key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not key:
        raise ModelUnavailable("no API key configured")
    from google import genai
    from google.genai import types
    from app.config import ASSISTANT_MODEL
    if _client is None:
        _client = genai.Client(api_key=key)
    cfg = types.GenerateContentConfig(temperature=0.1, response_mime_type="application/json", http_options=types.HttpOptions(timeout=25000))
    for attempt in range(2):
        try:
            return _client.models.generate_content(model=ASSISTANT_MODEL, contents=prompt, config=cfg).text or ""
        except Exception as exc:
            msg = str(exc)
            if any(k in msg for k in ("503", "UNAVAILABLE")):          # transient overload: one quick retry, then a short pause
                if attempt == 0:
                    time.sleep(1.5)
                    continue
                _blocked_until = time.monotonic() + 30
                raise ModelUnavailable(msg[:120]) from exc
            if any(k in msg for k in ("429", "RESOURCE_EXHAUSTED")):     # quota: back off longer
                _blocked_until = time.monotonic() + 90
                raise ModelUnavailable(msg[:120]) from exc
            raise
    return ""
