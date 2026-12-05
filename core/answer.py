from .ingest import SENT
from .retrieve import tokenize
from .compose import compose, strip_headings
from .verify import check as verify_check

NOT_FOUND = "Not found in the provided documents."


def _cites_source(draft, passage):
    """True if a short run of words from draft appears verbatim in passage."""
    p = " ".join(str(passage or "").split()).lower()
    words = " ".join(str(draft or "").split()).lower().split()
    if len(words) < 5:
        return " ".join(words) in p if words else False
    for i in range(len(words) - 4):
        if " ".join(words[i:i + 5]) in p:
            return True
    return False


def not_found(question):
    return {"question": question, "answer": NOT_FOUND, "citations": [], "confidence": 0.0,
            "needs_review": True, "verification": "skipped"}


def _coverage(qt, st, index):
    """IDF-weighted share of the question's words found in the sentence (0..1)."""
    total = sum(index.idf(t) for t in qt)
    return (sum(index.idf(t) for t in qt & st) / total) if total else 0.0


def answer(question, index, min_cov=0.25, review_below=0.7, llm=None):
    """Cited answer or 'not found'. Every real answer carries a citation.
    llm: optional callable(question, passage) -> str that rewrites the answer from the cited passage.

    verification records what the optional AI check did: "off" (checking disabled),
    "skipped" (not attempted at this confidence), "pass", "fail:<reason>" or
    "error:<reason>". A failed check never passes silently; it forces human review.
    """
    qt = set(tokenize(question))
    if not qt:
        return not_found(question)
    best = None
    for _score, ch in index.search(question, k=3):
        # Headings label the passage but are not evidence; strip them before
        # scoring sentences so a heading cannot fake coverage.
        body = strip_headings(ch["text"])
        sents = [s.strip() for s in SENT.split(body) if s.strip()]
        # Multi-sentence evidence is allowed when one sentence is not enough,
        # but keep the combined passage short so citations stay readable.
        for i in range(len(sents)):
            for j in range(i, min(i + 2, len(sents))):
                cand = " ".join(sents[i:j + 1])
                toks = set(tokenize(cand))
                matched = len(qt & toks)
                cov = _coverage(qt, toks, index)
                # Prefer a single sentence over a stitched one when they cover
                # the same number of question terms.
                key = (matched, 1 if i == j else 0, cov)
                if best is None or key > best[0]:
                    best = (key, cand, ch)
    if best is None or best[0][2] < min_cov:
        return not_found(question)
    cov = best[0][2]
    sent = best[1]
    ch = best[2]
    text, conf = sent, round(min(1.0, cov), 2)
    text, needs_human = compose(question, text)
    verification = "skipped"
    if needs_human:
        conf = min(conf, 0.5)
    elif conf >= review_below:
        v = verify_check(question, sent)
        verification = v["outcome"] + (":" + v["reason"] if v["reason"] else "")
        if not v["ok"]:
            conf = min(conf, 0.5)
    if llm is not None:
        # Headings label the passage; they are not evidence and can confuse both
        # a model and the deterministic mock. Pass only the body text.
        out = llm(question, strip_headings(ch["text"]))
        if out and out.strip():
            draft = out.strip()
            # A model draft is only usable if some of its wording actually appears
            # in the cited passage; otherwise it is unsupported and is routed to
            # review rather than being trusted.
            if _cites_source(draft, ch["text"]):
                text, conf = draft, round(min(conf, 0.9), 2)  # model output never earns full confidence
            else:
                text, conf = draft, min(conf, 0.5)
    return {
        "question": question,
        "answer": text,
        "citations": [{"source": ch["source"], "chunk_id": ch["id"], "section": ch.get("section", ""),
                        "passage": ch["text"], "highlight": text}],
        "confidence": conf,
        "needs_review": conf < review_below,
        "verification": verification,
    }
