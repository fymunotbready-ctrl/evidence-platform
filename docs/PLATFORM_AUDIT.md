# Evidence Platform — Complete Audit and Verified State

Repository: `fymunotbready-ctrl/evidence-platform`  
Branch: `master`  
Current verified commit: `418bb2a` (after M2/M3/M4/XLS write-back work)  
Tests: `python3 -m unittest discover -s tests` → **321 tests, OK**

## 1. What the product is

Evidence Platform is a Python web application and CLI that answers enterprise
security questionnaires from a customer's own policy documents. Every auto-answer
carries a cited source sentence; answers that cannot be supported are held for
human review. Nothing is exported until a named person approves every flagged
answer. Decisions are recorded in a tamper-evident audit log.

Primary web product: **Module B (Cybersecurity)**. Modules A (Healthcare), C
(Energy), D (Biotech) are CLI-only and disabled by default.

## 2. High-level architecture

- `core/`: ingest, retrieve (BM25), answer, compose, verify, review, audit,
  tenant, pipeline, CLI.
- `modules/cybersecurity/`: run/review/finalize/eval/memory/questionnaire readers.
- `server/`: HTTP API, auth/users/roles/sessions, billing, backup, connectors,
  Drive/OAuth, UI.
- `bench/`: synthetic benchmark (55 questions, 6 policy docs).
- `tests/`: 33 test files, 321 tests.
- `docs/`: security, runbook, architecture notes, legal drafts, M3 Drive notes,
  launch blockers.

Standard library only. No external Python dependencies required for core flows.

## 3. Implemented product capabilities

### Questionnaire ingestion
- Formats: `.xlsx`, `.xls`, `.docx`, `.csv`, text-based `.pdf`.
- `.xls` supports OLE2/BIFF and SpreadsheetML.
- Scanned PDFs are rejected with a clear error (no OCR).
- Upload opens a preview/correction step: questions can be edited/removed/added
  before drafting.
- Preview isolation between workspaces is tested.

### Answering pipeline
- Plan → retrieve → draft → critique → route (agent path).
- Extractive and optional LLM-assisted drafting.
- Confidence scoring and verification (`ok` / `failed` / `off`).
- Auto-answer only when supported; otherwise human review.
- Approved-answer memory reused on later runs for paraphrased questions.
- Reused answers surfaced in run response, export (`status = reused`), and audit.
- Memory entries carry policy-file hashes and are marked stale when source policy
  changes; stale entries excluded from reuse and trust center.

### Review and finalize
- Review queue shows flagged answers.
- Roles: admin, reviewer, viewer.
- Reviewer identity comes from session, never request body.
- Finalize blocks while anything is pending.
- Finalizing locks the run; later decisions are refused.
- Export cannot drift from decisions.

### Export
- `answers.xlsx` after a run.
- `final.xlsx` after finalize.
- `.xls` exports now write as SpreadsheetML and round-trip through readers.
- CSV exports supported.
- Drive export name preserves source name, spaces and em dash:
  `<source name> — answers.xlsx`.

### Accounts, auth, sessions
- Workspace creation by admin token; one-time owner password.
- scrypt password hashes; random session tokens stored as SHA-256 digests.
- HttpOnly, SameSite=Strict cookie or bearer token.
- Session TTL configurable.
- Rate limits per IP, workspace, account.
- CSRF control via `X-EP-Client: console`.
- Self-service password change; admin reset/disable/role change.
- Last active admin cannot be demoted/disabled.
- Legacy workspace repair.

### Billing and plans
- Trial / Team / Business plans with server-side limits.
- Stripe Checkout + Customer Portal + signed webhooks.
- Usage recorded per calendar month (UTC).
- Trial expiry blocks new work; data remains readable/exportable.
- Plan allowances tunable via env vars.

### Google Drive connector (code complete, OAuth app pending)
- `server/drive.py`: list, download, upload.
- `server/google_oauth.py`: code exchange, per-workspace 0600 token, refresh,
  revoke on disconnect.
- Connect/status/disconnect routes; 501 until OAuth app configured.
- Import Drive file/folder into policies or editable questionnaire preview.
- Finalized run's `final.xlsx` uploads back to Drive.
- Console panel hidden until OAuth configured.
- End-to-end fake-Drive test covers full flow and failure paths.

### Trust, audit, operations
- Tamper-evident audit log; admin download last 1,000 entries + integrity.
- Public workspace trust page from approved answers.
- Health endpoint checks data/engine/session/user stores.
- Admin metrics endpoint.
- Access log with request id, duration, user; rotation at 10 MB.
- Daily backups with retention; restore refuses non-empty target without force.
- Retention pruning for old runs.
- Proxy/IP handling.

### Demo
- `/demo` opt-in, no login, synthetic policies + seeded run.
- Demo reset safety: refuses to overwrite a non-demo `demo` workspace.
- Demo banner and reset link.

### Accuracy evidence
- Synthetic benchmark: 55 questions / 6 policy docs.
- Reported: 27 auto-correct, 12 good drafts, 1 miss, 0 unsafe.
- Agent path adds plan/critique/route trace.
- Hosted LLM path tested against loopback stub.

## 4. M2 status (questionnaire formats)

Done:
- Read `.xlsx`, `.xls`, `.docx`, `.csv`, text-based `.pdf`.
- Preview/correction step for all uploads.
- Write answers to `.xlsx`, `.xls` (SpreadsheetML), `.csv`.

Remaining:
- PDF/`.docx` exports remain `.xlsx` (original layout not preserved).
- Scanned PDFs require OCR (not supported).

## 5. M3 status (Google Drive)

Code complete through console panel and end-to-end API test. Remaining blocker:
human-only Google Cloud OAuth app and consent screen.

## 6. M4 status (approved-answer reuse)

Done:
- Memory learned on finalize.
- Reused on next run (skips engine) for paraphrased questions.
- Reused surfaced in run response, export, finalize audit.
- Policy hash + stale marking on policy replacement/hash change.
- Stale excluded from reuse and trust center.

Partly done / hidden tests may require API adjustments.

## 7. M5-M8 status

- M5: review queue, roles, audit, blocking export done; category assignment,
  notifications, due dates not done.
- M6: public trust page exists; publishing controls and value report not done.
- M7: self-serve signup, seeded demo, empty states done; measured onboarding not.
- M8: synthetic benchmark done; real permissioned questionnaires + answer key not.

## 8. Blocked / human-only items

See `docs/LAUNCH_BLOCKERS.md`. Summary:
- Google Cloud OAuth app and consent screen.
- Stripe live keys, webhook, MFA.
- Real LLM key and real customer questionnaires.
- Legal entity, DPA, counsel review.
- Off-host backups, restore drill.
- Monitoring/alerting, error tracking.
- Independent penetration test.
- At-rest encryption decision.

## 9. Verification performed

- `python3 -m unittest discover -s tests`: 321 OK.
- Targeted suites pass: memory, run memory, finalize API, questionnaire formats,
  Google connector, product.
- `git diff --check`: clean.
- Manual API smoke test confirmed reused count and stale marking.

## 10. Known limitations

- No independent pen test or security certification.
- Legal documents are drafts, not counsel-reviewed.
- Accuracy evidence is synthetic only.
- No at-rest encryption, no off-host backup unless configured.
- No multi-region failover or external alerting.
- Real customer questionnaires have not been tested.
- Demo data is disposable and resets.

## 11. Suggested prompt for another AI agent

"Analyze the Evidence Platform repository. It is a Python web app + CLI that answers
security questionnaires from a customer's own policies, with cited sources, human
review, tamper-evident audit logs, roles, billing, backups, and Google Drive
connector code. Current state: 321 tests passing, M2 mostly done (XLS write-back
added), M3 code complete but blocked on Google OAuth app, M4 approved-answer reuse
with stale marking done, M5-M8 partly done, launch blockers are human-only. Review
`STATUS.md`, `docs/PLATFORM_AUDIT.md`, `docs/LAUNCH_BLOCKERS.md`, and
`README.md`, then propose the next highest-value engineering step without
touching human-only items."