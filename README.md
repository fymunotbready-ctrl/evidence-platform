# Evidence Platform
Run tests: `bash run_tests.sh`   Demo: `python3 -m core.cli demo`

## Web console
`EP_ADMIN_TOKEN=... python3 -m server.app --port 8080`, then open http://localhost:8080.
Create a workspace once (admin only; returns the workspace token, shown once):
`curl -s -X POST localhost:8080/api/workspaces -H "X-Admin-Token: $EP_ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"name":"acme"}'`
In the console: paste the token, upload policy documents, upload a questionnaire,
review every flagged answer, then finalize and download the export. Finalizing
locks the run: later approve/reject/edit calls on it are refused, so an export
cannot drift from the decisions that produced it.

## What this is not
- Not a certification, audit opinion or guarantee that an answer is correct. Every
export is a draft a named human must approve; approve/reject/edit is recorded in a
tamper-evident audit log.
- No user accounts, SSO, MFA, billing or email yet: a workspace is one shared bearer
token, so team members share it and the reviewer name is self-declared.
- No backups, retention policy or DPA yet. Keep synthetic data only until those exist.

## Module B (Cybersecurity)
Answer a questionnaire:
`python3 -m modules.cybersecurity.cli run CLIENT POLICY_FOLDER questions.csv answers.csv`
Review: `... review CLIENT` then `approve|reject|edit CLIENT ID`; export: `... finalize CLIENT answers.csv final.csv`
Accuracy check (weekly): `python3 -m modules.cybersecurity.cli eval --log`

## AI check (optional, off by default)
A yes/no check asks a model whether one evidence sentence really answers the question.
Provider modes (`EP_LLM_PROVIDER`, or `hosted` when only `EP_LLM_URL` is set):
- `off` (default): no model calls.
- `mock`: deterministic in-process stand-in; no network; tests and demos only.
- `local`: OpenAI-compatible endpoint on this machine; the URL must be loopback.
- `hosted`: OpenAI-compatible endpoint over the network.

`EP_LLM_LOCAL_ONLY=1` refuses any non-loopback endpoint, so a run stays on this machine.
Every run response reports `verify.status` (`ok` / `failed` / `off`) with counts by
failure reason, and every export carries `provider_mode`, `local_only` and a
per-answer `verification` value (`pass`, `off`, `fail:<reason>`, `error:<reason>`).
A failed check never passes an answer: it is clamped to human review.
Timeouts and retries: `EP_LLM_TIMEOUT` seconds per attempt (default 30) and
`EP_LLM_RETRIES` attempts (default 3); only 429, 5xx, timeout and connection
errors are retried, other HTTP errors fail immediately with their status.

## Module A (Healthcare) - SYNTHETIC data only
Draft an appeal: `python3 -m modules.healthcare.cli appeal CLIENT POLICY_FOLDER denial.txt [--facts facts.txt]`
Accuracy check: `python3 -m modules.healthcare.cli eval --log`
Review queue: `python3 -m modules.cybersecurity.cli review CLIENT`

## Module C (Energy / CloseLoop Pro)
Quote from a bill: `python3 -m modules.energy.cli quote CLIENT "Smith house" --bill-file bill.txt --state AZ --pdf quote.pdf`
Quote from usage: `... quote CLIENT NAME --kwh-year 10800 --psh 5 --rate 0.15 [--battery-kw 2 --battery-hours 10]`
Projects: `... projects CLIENT` | `... show CLIENT P-0001` | `... status CLIENT P-0001 sent|won|lost`
Accuracy check: `python3 -m modules.energy.cli eval --log`
Default prices, sun hours and rates are APPROXIMATE samples: set your own before quoting real customers.

## Module D (Biotech research evidence finder)
Finds and cites published research. Never gives medical, dosing or treatment advice.
Ask: `python3 -m modules.biotech.cli ask CLIENT PAPERS_FOLDER "your question"`
Fetch open-access papers: `python3 -m modules.biotech.cli fetch "kinase inhibitor" ~/papers --max 5`
Accuracy check: `python3 -m modules.biotech.cli eval --log`
