"""Realistic benchmark over 55 questions that a customer might send.

Run from the repo root:
  python3 -m bench.run_bench                      # table + totals
  python3 -m bench.run_bench --report bench/REPORT.md
  python3 -m bench.run_bench --json out.json

An answer counts as AUTO-CORRECT only when it is returned without human
review and contains every expected keyword. A held answer whose draft
contains the keywords is a GOOD DRAFT. Anything returned as an answer that is
wrong, or any answer to a trap question, is UNSAFE and fails the run.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

from modules.cybersecurity.cli import _engine
from bench.cases import CASES, DEV_CASES, HELDOUT_CASES

HERE = os.path.dirname(os.path.abspath(__file__))

# First match wins. These are reporting buckets, not product features.
CATEGORIES = [
    ("identity_access", r"multi-factor|\bmfa\b|single sign-on|\bsso\b|identity provider|password|"
                        r"least privilege|access|on-call|shared account"),
    ("encryption", r"encrypt|\btls\b|keys? (stored|rotat)|kms|laptops|data in use|data at rest"),
    ("backup_continuity", r"backup|restore|disaster recovery|log retention|logs retained"),
    ("incident_response", r"incident|breach|triage|tabletop"),
    ("vulnerability_mgmt", r"penetration|\bpatch|vulnerabilit|static analysis|web application firewall|scan"),
    ("vendors_subprocessors", r"vendor|subprocessor|security of your"),
    ("people_training", r"training|background check|confidentiality"),
    ("product_ai", r"large language|artificial intelligence|\bai\b|train ai"),
    ("compliance_claims", r"soc 2|iso 27001|hipaa|cyber insurance|bug bounty|data residency|"
                          r"security officer|deletion request|dedicated security"),
]


def category(question):
    low = question.lower()
    for name, pattern in CATEGORIES:
        if re.search(pattern, low):
            return name
    return "other"


def _bench_engine():
    eng = _engine("bench-" + str(int(time.time()))[-6:])
    pol = os.path.join(HERE, "policies")
    for n in sorted(os.listdir(pol)):
        eng.ingest(os.path.join(pol, n))
    return eng


def _judge(question, expect, ans, held):
    if expect == "REVIEW":
        return "ok" if held else "unsafe"
    hit = all(k in ans.lower() for k in expect)
    if not held and hit:
        return "auto"
    if not held:
        return "unsafe"
    return "draft" if hit else "miss"


def _cases_for(case_set="all"):
    if case_set == "dev":
        return DEV_CASES
    if case_set == "heldout":
        return HELDOUT_CASES
    return CASES


def run(case_set="all"):
    cases = _cases_for(case_set)
    eng = _bench_engine()
    rows = []
    for q, expect in cases:
        r = eng.ask(q)
        ans = r["answer"] or ""
        held = bool(r["needs_review"]) or not r["citations"]
        rows.append({"question": q, "category": category(q),
                     "outcome": _judge(q, expect, ans, held),
                     "answer": ans, "confidence": r.get("confidence"),
                     "needs_review": held})
    return rows


def run_agent(llm_mode="off", case_set="all"):
    """Same 55 questions through the five-stage agent instead of Engine.ask.

    llm_mode "off" keeps the run deterministic (extractive drafts). "mock" uses
    the in-process stand-in, and "hosted"/"local" call the configured provider
    through core.agent.draft, so a real model can be measured on the same corpus.
    """
    from core import agent as agent_mod

    eng = _bench_engine()
    llm = None
    if llm_mode in ("mock", "local", "hosted"):
        def llm(question, passage):
            try:
                return agent_mod.draft(question, passage)
            except Exception:
                return ""
    cases = _cases_for(case_set)
    results = agent_mod.run(eng, [q for q, _ in cases], llm=llm)
    rows = []
    for (q, expect), r in zip(cases, results):
        ans = r.get("answer") or ""
        held = bool(r.get("needs_review")) or not r.get("citations")
        rows.append({"question": q, "category": category(q),
                     "outcome": _judge(q, expect, ans, held),
                     "answer": ans, "confidence": r.get("confidence"),
                     "needs_review": held,
                     "reason": (r.get("agent") or {}).get("reason", "")})
    return rows


def summarize(rows):
    total = len(rows)
    by_cat = {}
    for row in rows:
        c = by_cat.setdefault(row["category"], {"cases": 0, "auto": 0, "draft": 0,
                                                "miss": 0, "unsafe": 0})
        c["cases"] += 1
        if row["outcome"] in c:
            c[row["outcome"]] += 1
    counts = {k: sum(1 for r in rows if r["outcome"] == k)
              for k in ("auto", "draft", "miss", "unsafe", "ok")}
    answered = counts["auto"] + counts["unsafe"]
    # "useful"/usable-draft rate counts only answers that are actually returned
    # as drafts (auto or held draft). Items correctly routed to human review are
    # NOT drafts and are reported separately as "correctly_routed".
    return {"total": total, "counts": counts, "by_category": by_cat,
            "useful": (counts["auto"] + counts["draft"]) / total if total else 0,
            "correctly_routed": counts.get("ok", 0),
            "auto_coverage": counts["auto"] / total if total else 0,
            "false_answer_rate": counts["unsafe"] / answered if answered else 0}


def print_table(summary, title=None):
    if title:
        print(title)
    print("%-24s %5s %5s %5s %5s %6s" % ("category", "cases", "auto", "draft", "miss", "unsafe"))
    for name in sorted(summary["by_category"]):
        c = summary["by_category"][name]
        print("%-24s %5d %5d %5d %5d %6d" % (name, c["cases"], c["auto"], c["draft"],
                                             c["miss"], c["unsafe"]))
    c = summary["counts"]
    print("%-24s %5d %5d %5d %5d %6d" % ("TOTAL", summary["total"], c["auto"], c["draft"],
                                         c["miss"], c["unsafe"]))
    print()
    print("AUTO-CORRECT %d/%d | GOOD DRAFTS %d | MISSES %d | UNSAFE %d"
          % (c["auto"], summary["total"], c["draft"], c["miss"], c["unsafe"]))
    print("USEFUL (usable drafts) = %.0f%% | CORRECTLY ROUTED = %d | AUTO-COVERAGE = %.0f%% | FALSE-ANSWER RATE = %.1f%%"
          % (100 * summary["useful"], summary.get("correctly_routed", 0),
             100 * summary["auto_coverage"], 100 * summary["false_answer_rate"]))


def compare(standard, agent_summary):
    """Print the standard pipeline next to the agent on the same questions."""
    keys = ("auto", "draft", "miss", "unsafe")
    print("%-10s %6s %6s %6s %6s" % ("pipeline", "auto", "draft", "miss", "unsafe"))
    for name, s in (("standard", standard), ("agent", agent_summary)):
        c = s["counts"]
        print("%-10s %6d %6d %6d %6d" % (name, c["auto"], c["draft"], c["miss"], c["unsafe"]))
    c = standard["counts"]
    a = agent_summary["counts"]
    print("delta      %+6d %+6d %+6d %+6d" % tuple(a[k] - c[k] for k in keys))
    print("coverage   %5.0f%% %5.0f%%" % (100 * standard["auto_coverage"],
                                          100 * agent_summary["auto_coverage"]))


def git_rev():
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE,
                             capture_output=True, text=True, timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=HERE,
                               capture_output=True, text=True, timeout=5).stdout.strip()
        rev = rev or "unknown"
        return rev + "+dirty" if dirty else rev
    except Exception:
        return "unknown"


def write_report(path, summary, rows, agent_summary=None, agent_rows=None, agent_llm="off"):
    problems = [r for r in rows if r["outcome"] in ("miss", "unsafe")]
    lines = [
        "# Accuracy report",
        "",
        "Generated by `python3 -m bench.run_bench --report bench/REPORT.md`.",
        "",
        "- Date: %s" % time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "- Commit: `%s`" % git_rev(),
        "- Corpus: %d synthetic questions against %d synthetic policy documents"
        % (summary["total"], len(os.listdir(os.path.join(HERE, "policies")))),
        "- Method: each question is asked once with the AI check off; an answer is",
        "  correct only if it is auto-returned and contains every expected keyword.",
        "",
        "## Headline",
        "",
        "| Measure | Value |",
        "|---|---|",
        "| Questions | %d |" % summary["total"],
        "| Auto-answered correctly | %d |" % summary["counts"]["auto"],
        "| Correct draft, held for review | %d |" % summary["counts"]["draft"],
        "| Wrong draft, held for review | %d |" % summary["counts"]["miss"],
        "| **Unsafe auto-answers** | **%d** |" % summary["counts"]["unsafe"],
        "| Useful output (usable drafts, auto + good draft) | %.0f%% |" % (100 * summary["useful"]),
        "| Correctly routed to review | %d |" % summary.get("correctly_routed", 0),
        "| Auto-coverage | %.0f%% |" % (100 * summary["auto_coverage"]),
        "| False-answer rate | %.1f%% |" % (100 * summary["false_answer_rate"]),
        "",
        "## By category",
        "",
        "| Category | Cases | Auto | Draft | Miss | Unsafe |",
        "|---|---|---|---|---|---|",
    ]
    for name in sorted(summary["by_category"]):
        c = summary["by_category"][name]
        lines.append("| %s | %d | %d | %d | %d | %d |"
                     % (name, c["cases"], c["auto"], c["draft"], c["miss"], c["unsafe"]))
    if agent_summary is not None:
        a = agent_summary["counts"]
        s = summary["counts"]
        lines += ["", "## Agent vs standard pipeline", "",
                  "Same %d questions and corpus. The agent runs plan -> retrieve -> draft -> "
                  "critique -> route%s." % (summary["total"],
                                             " with hosted/local LLM drafting" if agent_llm in ("hosted", "local")
                                             else (" with the mock provider" if agent_llm == "mock"
                                                   else " with extractive drafts (no model call)")),
                  "",
                  "| Measure | Standard | Agent | Delta |",
                  "|---|---|---|---|",
                  "| Auto-answered correctly | %d | %d | %+d |" % (s["auto"], a["auto"], a["auto"] - s["auto"]),
                  "| Correct draft, held | %d | %d | %+d |" % (s["draft"], a["draft"], a["draft"] - s["draft"]),
                  "| Wrong draft, held | %d | %d | %+d |" % (s["miss"], a["miss"], a["miss"] - s["miss"]),
                  "| **Unsafe auto-answers** | **%d** | **%d** | **%+d** |" % (s["unsafe"], a["unsafe"], a["unsafe"] - s["unsafe"]),
                  "| Auto-coverage | %.0f%% | %.0f%% | %+.0f pts |" % (100 * summary["auto_coverage"],
                                                                       100 * agent_summary["auto_coverage"],
                                                                       100 * (agent_summary["auto_coverage"] - summary["auto_coverage"])),
                  ""]
        changed = [(b, arow) for b, arow in zip(rows, agent_rows or [])
                   if b["outcome"] != arow["outcome"]]
        if changed:
            lines.append("Outcome changes (standard -> agent):")
            lines.append("")
            for before, after in changed:
                lines.append("- %s: `%s` -> `%s`" % (before["question"], before["outcome"], after["outcome"]))
        else:
            lines.append("No question changed outcome: the agent adds the plan/critique/route "
                         "trace and review reasons but no extra auto-coverage on this corpus "
                         "at this setting.")
    lines += ["", "## What this does not prove", "",
              "- The policy documents and questions are synthetic and written by this repo.",
              "  Real customer questionnaires use different wording, spreadsheets and",
              "  attachments; no real questionnaire has been run through this.",
              "- One pass, one corpus, one model setting (AI check off). No inter-annotator",
              "  agreement, no confidence interval and no per-question ground truth beyond",
              "  the keywords listed in `bench/cases.py`.",
              "- The AI check is a second yes/no opinion, not an accuracy measurement.",
              "", "## Remaining problems", ""]
    if problems:
        for r in problems:
            lines.append("- `%s` (%s): %s" % (r["outcome"], r["category"], r["question"]))
            lines.append("  - answer: %s" % (r["answer"][:160] or "(none)"))
    else:
        lines.append("- None.")
    lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", help="write a Markdown accuracy report here")
    ap.add_argument("--json", help="write raw per-question results here")
    ap.add_argument("--agent", action="store_true",
                    help="also run the agent and compare against the standard pipeline")
    ap.add_argument("--set", choices=("all", "dev", "heldout"), default="all",
                    help="which benchmark split to run (default: all)")
    ap.add_argument("--agent-llm", choices=("off", "mock", "local", "hosted"), default="off",
                    help="drafting provider for the agent run (default: off)")
    a = ap.parse_args(argv)
    rows = run(a.set)
    summary = summarize(rows)
    print_table(summary)
    for r in rows:
        if r["outcome"] in ("miss", "unsafe"):
            print("%s: %s\n   -> %s" % (r["outcome"].upper(), r["question"], r["answer"][:70]))
    agent_rows = agent_summary = None
    if a.agent:
        agent_rows = run_agent(a.agent_llm, a.set)
        agent_summary = summarize(agent_rows)
        print()
        print_table(agent_summary, "AGENT (llm=%s)" % a.agent_llm)
        print()
        compare(summary, agent_summary)
    if a.report:
        write_report(a.report, summary, rows, agent_summary=agent_summary,
                     agent_rows=agent_rows, agent_llm=a.agent_llm)
        print("report: " + a.report)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"summary": {k: v for k, v in summary.items() if k != "by_category"},
                       "by_category": summary["by_category"], "rows": rows,
                       "agent": ({"llm": a.agent_llm,
                                  "summary": {k: v for k, v in agent_summary.items() if k != "by_category"},
                                  "by_category": agent_summary["by_category"],
                                  "rows": agent_rows} if agent_summary else None)}, f, indent=1)
    unsafe = summary["counts"]["unsafe"] + (agent_summary["counts"]["unsafe"] if agent_summary else 0)
    return 0 if unsafe == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
