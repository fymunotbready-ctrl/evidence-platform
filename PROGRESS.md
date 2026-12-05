# PROGRESS

- Baseline: `python3 -m unittest discover -s tests` Ran 321 tests in 23.276s OK
- Created `EVIDENCE_BUILD.md`, `TASKS.md`, `PROGRESS.md` from build harness.- 1.1 Dockerfile now binds 0.0.0.0:8080 with healthcheck; docker-compose.yml starts app with persistent named volume. Tests: 321 OK.
- 1.2 Added .env.example and config_errors()/validate_config(); app exits with a clear error when EP_ADMIN_TOKEN is missing. Tests: 321 OK.
- 1.3 Secure cookies now follow EP_BASE_URL (https) in addition to X-Forwarded-Proto. Tests: 321 OK.
- 1.4 Added docs/DEPLOY.md for Docker, Render, Fly.io and VPS deployment plus backup/restore. Tests: 321 OK.
- 1.5 BLOCKED: Docker unavailable; local /api/health passed and scripts/container_smoke.sh added (see BLOCKED.md).
- 2.1 Added 6 policy docs and dev/held-out benchmark splits (118 + 50 = 168 cases). Tests: 321 OK.
- 2.2 Recorded held-out baseline in docs/ACCURACY.md (useful 32%, unsafe 1). Tests: 321 OK.
- Phase 2 complete: held-out usable-draft 76%, unsafe 0; correctly routed 12. Full suite 321 OK. (useful metric corrected: routed review items no longer counted as drafts)
- Added FINAL_REPORT.md summarizing tested/untested.
- Phase 3 (started): 3.4 Review UI polish (complete) — review list returns cited passage + source; UI renders supporting sentence; bulk-approve-high-confidence endpoint + button; keyboard shortcuts (a approve, r reject, e focus edit). Tests: 321 OK.
- 3.2 Sample download: added public /samples.zip route serving bundled sample questionnaire + policies; landing page button. Tests: 321 OK.
- 3.3 Concierge mode: added POST /api/concierge/run (admin-token gated) that runs a questionnaire in a customer workspace, issues an MFA-exempt reviewer session, returns a tokenized review link. UI auto-opens the run from ?run=. Tests: 321 OK.
- 3.5 Value report: added /api/value-report (+ aliases) and /value/<workspace> page plus in-app panel; aggregates runs/questions/auto/reviewed/finalized and estimated hours saved (labeled estimate). Tests: 321 OK.
- 3.6 Demo script: docs/DEMO_SCRIPT.md added.
- 7.4 Security review package: docs/SECURITY_REVIEW_PACKAGE.md added.
- (Partial, not claimed complete) Run meta endpoints (categories/assignments/due_date/published) and access-request placeholder exist but are thin; 4.1/4.2/5.1/5.2/6.1/7.2 reverted to unchecked pending real implementation.
