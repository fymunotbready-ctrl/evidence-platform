"""Vertical questionnaire agent.

The agent is deliberately narrow: it plans one security question, retrieves
policy passages, drafts an answer with a citation, checks the draft, and routes
it to auto-approve or human review. It has no browser, no customer-facing send
tool and no write access beyond the run it was given. That is the safety
boundary that makes the workflow usable for security reviews.
"""
from .answer import answer
from .compose import is_yes_no
from .verify import check as verify_check

AGENT_NAME = "security-questionnaire-agent"
PIPELINE = "plan -> retrieve -> draft -> critique -> route"

DRAFT_PROMPT = ("You draft answers for security questionnaires.\n"
                "Use ONLY the evidence below. Do not add facts, promises or scope.\n"
                "If the evidence does not fully answer the question, reply exactly NOT_SUPPORTED.\n"
                "Question: %s\nEvidence: %s\n"
                "Write one or two concise sentences with no preamble.")


def draft(question, passage, complete=None, max_tokens=300):
    """One grounded drafting call against the configured model provider.

    Returns "" when the model declines (NOT_SUPPORTED) or returns nothing, so
    callers keep the extractive answer. Provider errors propagate; the agent
    catches them and falls back. ``complete`` is injectable for tests.
    """
    if complete is None:
        from .verify import complete as complete
    out = complete(DRAFT_PROMPT % (question, passage), max_tokens=max_tokens)
    out = (out or "").strip()
    if not out or "NOT_SUPPORTED" in out.upper():
        return ""
    return out

_DOMAINS = (
    ("encryption", ("encrypt", "aes", "tls", "at rest", "in transit")),
    ("access", ("access", "mfa", "authentication", "least privilege", "role")),
    ("backup", ("backup", "restore", "retention", "retained")),
    ("incident", ("incident", "breach", "notify", "notification")),
    ("hosting", ("host", "hosted", "region", "cloud", "aws", "azure", "gcp")),
    ("vendors", ("vendor", "subprocessor", "supplier", "third party")),
    ("testing", ("pentest", "penetration", "vulnerability", "scan", "bug bounty")),
    ("certification", ("soc 2", "soc2", "iso 27001", "hipaa", "pci")),
)


def classify(question):
    """Small deterministic planner. Keeps the trace useful without an LLM call."""
    q = (question or "").lower()
    domain = "general"
    for name, words in _DOMAINS:
        if any(word in q for word in words):
            domain = name
            break
    return {"intent": "yes_no" if is_yes_no(question) else "open", "domain": domain}


def _reason(result):
    if not result.get("citations"):
        return "no supporting evidence in the policy library"
    verification = str(result.get("verification") or "")
    if verification.startswith(("fail:", "error:")):
        return "model check did not pass"
    if result.get("needs_review"):
        return "confidence below the auto-answer threshold"
    return "cited and checked"


def run(engine, questions, llm=None, review_below=0.75, actor="agent"):
    """Run the five-stage pipeline over questions and queue every gap.

    ``llm`` is an optional callable(question, passage) -> draft. When it returns
    empty, the deterministic extractive answer is used. A generated draft is
    checked again before it can be auto-approved.
    """
    results = []
    for question in questions:
        plan = classify(question)
        hits = engine.index.search(question, k=3)
        draft = {"text": ""}
        drafted = None

        def draft_with_llm(q, passage):
            if llm is None:
                return ""
            try:
                out = llm(q, passage)
            except Exception:
                out = ""
            draft["text"] = out or ""
            return draft["text"]

        result = answer(question, engine.index, llm=draft_with_llm if llm else None,
                        review_below=review_below)
        if draft["text"] and result.get("citations"):
            drafted = "llm"
            # A generated answer must also survive the check, not just its source.
            verdict = verify_check(question, result["answer"])
            result["verification"] = verdict["outcome"] + (
                ":" + verdict["reason"] if verdict["reason"] else "")
            if not verdict["ok"]:
                result["confidence"] = min(float(result.get("confidence") or 0), 0.5)
                result["needs_review"] = True
        elif result.get("citations"):
            drafted = "extractive"

        result["needs_review"] = bool(result.get("needs_review"))
        result["automation"] = "review" if result["needs_review"] else "auto"
        reason = _reason(result)
        trace = [
            {"stage": "plan", "status": "ok",
             "detail": "%s question; %s" % (plan["intent"], plan["domain"])},
            {"stage": "retrieve", "status": "ok" if hits else "gap",
             "detail": ("%d candidate passage(s)" % len(hits)) if hits else "no matching policy passage"},
            {"stage": "draft", "status": "ok" if drafted else "gap",
             "detail": ("grounded LLM draft" if drafted == "llm"
                        else ("extractive draft" if drafted == "extractive"
                              else "no supported draft"))},
            {"stage": "critique",
             "status": str(result.get("verification") or "skipped"),
             "detail": ("AI check off" if result.get("verification") == "off"
                        else ("checked" if str(result.get("verification", "")).startswith("pass")
                              else "not passed / not attempted"))},
            {"stage": "route", "status": result["automation"], "detail": reason},
        ]
        result["agent"] = {"name": AGENT_NAME, "pipeline": PIPELINE,
                           "trace": trace, "reason": reason}
        if result["needs_review"]:
            result["review_id"] = engine.queue.add(result)
        engine.audit.append(actor, "agent_ask", {
            "q": question,
            "confidence": result.get("confidence"),
            "automation": result["automation"],
            "sources": [c.get("chunk_id") for c in result.get("citations", [])],
            "reason": reason,
        })
        results.append(result)
    return results
