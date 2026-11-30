# STATE (no secrets). Updated 2026-11-30

## Product
AI agent that fills enterprise security questionnaires from the customer's own policy docs. Every auto-answer has a cited source. Never guesses; unsure goes to human review.

## Invariants
UNSAFE=0; cited source on every auto-answer; every export human-approved; reviewer identity comes from the session, never from a typed name; tenant isolation and deletion; no secrets in logs, git or screenshots; standard library only; no medical advice.

## Code
`~/evidence-platform`, branch `freebuff/ed801485878c1179d5c567dc`.
- `core/`: ingest (incl. built-in PDF text fallback), retrieve, answer, compose, verify, review, audit, tenant, pipeline, cli.
- `modules/cybersecurity/`: run, review, finalize, eval, memory; `questionnaire.py` for xlsx/docx/csv.
- `server/`: `app.py` (API, roles, sessions, rate limits, health, metrics), `auth.py` (users/roles/sessions), `ui.py` (console), `backup.py` (snapshot/restore/retention).
- `bench/`: 6 synthetic policies, 55 cases, per-category report (`REPORT.md`), `live_bench.py`.
- `tests/`: 209 tests.
- `docs/`: `SECURITY.md`, `RUNBOOK.md`, `legal/` drafts (terms, privacy, DPA, subprocessors).

## Verified results (2026-11-30, this machine)
- `bash run_tests.sh`: 209 tests, OK, exit 0.
- `python3 -m bench.run_bench`: 27 auto-correct, 12 good drafts, 1 miss, 0 unsafe; useful 71%, auto-coverage 49%, false-answer rate 0%.
- `python3 -m modules.cybersecurity.cli eval`: 28/28, 0 unsafe.
- Console flow verified earlier on this branch: login, upload, run, review, finalize, download, locked runs.

## Verified in this session
- Accounts/roles: workspace create → owner + one-time password; login; viewer read-only; reviewer cannot manage team; server-derived reviewer; logout/reset/disable revoke sessions; role changes apply to open sessions; last admin cannot be disabled or demoted; self-service password change; legacy/no-admin workspace repair; CSRF and cross-site login refusal.
- Backups: snapshot/restore round trip, non-empty restore refusal, prune, retention purge, archive check, no recursion when the destination is inside the data root.
- Observability: deep `/api/health` (data, engine, sessions, user stores), admin `/api/metrics` (process + workspace), admin `/api/audit` with chain integrity, request id + duration + user in `access.log`, rotation at 10 MB.
- Concurrency: per-workspace locks, so a slow run does not block decisions in other workspaces.
- Rate limits: per IP (30/min), per workspace (120/min), sign-in per IP (30/15 min) and per account (10/15 min); permission denials and expired sessions never lock an address out.
- PDF: Flate and uncompressed text PDFs via the built-in extractor, with poppler absent.

## Not verified here
- No Docker in the VM: image build runs in CI (`container` job), not locally.
- No live hosted model call (no key/network to a provider); retries/failures proven against stub servers only.
- No independent penetration test, no lawyer review of `docs/legal/`, no real customer questionnaire.
- The hosted Railway deployment, CI status and logs are not accessible from here.

## Open issues
1. Legal drafts still need entity name, address, jurisdiction, support and security contacts, and counsel review.
2. No SSO/MFA; password reset is admin-driven (no email).
3. Accuracy evidence is synthetic: 55 questions, one corpus, one pass.
4. Backups stay on the same disk unless an operator copies them off-host.
5. PDFs that need OCR are rejected, not read.
