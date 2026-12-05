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
