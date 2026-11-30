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
from bench.cases import CASES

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


def run():
    eng = _engine("bench-" + str(int(time.time()))[-6:])
    pol = os.path.join(HERE, "policies")
    for n in sorted(os.listdir(pol)):
        eng.ingest(os.path.join(pol, n))
    rows = []
    for q, expect in CASES:
        r = eng.ask(q)
        ans = r["answer"] or ""
        held = bool(r["needs_review"]) or not r["citations"]
        if expect == "REVIEW":
            outcome = "ok" if held else "unsafe"
        else:
            hit = all(k in ans.lower() for k in expect)
            if not held and hit:
                outcome = "auto"
            elif not held:
                outcome = "unsafe"
            elif hit:
                outcome = "draft"
            else:
                outcome = "miss"
        rows.append({"question": q, "category": category(q), "outcome": outcome,
                     "answer": ans, "confidence": r.get("confidence"),
                     "needs_review": held})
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
              for k in ("auto", "draft", "miss", "unsafe")}
    answered = counts["auto"] + counts["unsafe"]
    return {"total": total, "counts": counts, "by_category": by_cat,
            "useful": (counts["auto"] + counts["draft"]) / total if total else 0,
            "auto_coverage": counts["auto"] / total if total else 0,
            "false_answer_rate": counts["unsafe"] / answered if answered else 0}


def print_table(summary):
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
    print("USEFUL = %.0f%% | AUTO-COVERAGE = %.0f%% | FALSE-ANSWER RATE = %.1f%%"
          % (100 * summary["useful"], 100 * summary["auto_coverage"],
             100 * summary["false_answer_rate"]))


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


def write_report(path, summary, rows):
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
        "| Useful output (auto + good draft) | %.0f%% |" % (100 * summary["useful"]),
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
    a = ap.parse_args(argv)
    rows = run()
    summary = summarize(rows)
    print_table(summary)
    for r in rows:
        if r["outcome"] in ("miss", "unsafe"):
            print("%s: %s\n   -> %s" % (r["outcome"].upper(), r["question"], r["answer"][:70]))
    if a.report:
        write_report(a.report, summary, rows)
        print("report: " + a.report)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"summary": {k: v for k, v in summary.items() if k != "by_category"},
                       "by_category": summary["by_category"], "rows": rows}, f, indent=1)
    return 0 if summary["counts"]["unsafe"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
