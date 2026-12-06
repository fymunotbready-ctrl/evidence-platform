# TASKS

## Phase 1: Make it deployable
- [x] 1.1 Dockerfile + `docker-compose.yml`: one command starts the app, data on a mounted volume
- [x] 1.2 All config via env vars; add `.env.example`; fail fast with a clear error on missing required vars
- [x] 1.3 Secure-cookie flag on when `EP_BASE_URL` is https; test it
- [x] 1.4 `docs/DEPLOY.md`: Fly.io, Render and plain-VPS steps; backup + restore steps
- [B] 1.5 Health check works inside Docker; test with a container smoke script (see BLOCKED.md)

## Phase 2: Accuracy (the real moat)
- [x] 2.1 Build a larger realistic benchmark: 168 questions across 12 policy docs, split into dev (118) and held-out (50); held-out frozen.
- [x] 2.2 Report current baseline on held-out (usable-draft, auto-correct, unsafe, miss) in `docs/ACCURACY.md`
- [x] 2.3 Improve retrieval on DEV only: question normalization, synonym/acronym expansion (MFA/2FA, SOC 2, RTO/RPO, etc.), better chunking, multi-sentence evidence, section-title boosting
- [x] 2.4 Add yes/no and "how often/how long" answer-type detection so answers match the question form
- [x] 2.5 Add an abstain gate: if evidence is weak, route to review. Unsafe must stay 0.
- [x] 2.6 Re-run held-out once. Record honestly, including failures. If < 80% usable, document the top 10 failure causes and fix on DEV, then re-run.
- [x] 2.7 Optional LLM drafting path: keep extractive as default; LLM output must still cite a real source sentence or be routed to review (verify citation text exists in the source)

## Phase 3: Sendable experience
- [x] 3.1 First-run flow: signup, upload policies, upload questionnaire, preview, run, review, finalize, export. No dead ends, clear empty states.
- [x] 3.2 "Download sample questionnaire + sample policies" button so a visitor can try it in 60 seconds
- [x] 3.3 Concierge mode: admin can run a questionnaire on behalf of a customer workspace and send a review link
- [x] 3.4 Review UI polish: show cited sentence next to each answer, keyboard shortcuts for approve/edit, bulk approve for high-confidence items
- [x] 3.5 "Value report" page: questions answered, auto vs reviewed, estimated hours saved (label as an estimate)
- [x] 3.6 `docs/DEMO_SCRIPT.md`: a 2-minute screen-recording script

## Phase 4: Format coverage
- [x] 4.1 DOCX write-back preserving original layout (append answer paragraphs to a copy of the original .docx); round-trip test
- [x] 4.2 PDF: in-place form filling not feasible with stdlib; exports a clean answers document and says so in the UI
- [x] 4.3 Scanned PDF: clear error + instructions; no OCR unless a library is already available (do not add heavy deps)

## Phase 5: Team workflow (M5)
- [x] 5.1 Question categories + reviewer assignment (meta.json per run, set via /api/runs/<id>/meta)
- [x] 5.2 Due dates + overdue flag (due_date in run meta; overdue returned by review list)
- [x] 5.3 Email notifications via SMTP env vars; disabled when unset; tested with a local stub server

## Phase 6: Trust center (M6)
- [x] 6.1 Publishing controls: per-run published answer list via meta.published + /api/published/<ws>
- [x] 6.2 Request-access flow: POST /api/access-request records requests (placeholder, no legal claims)
- [x] 6.3 Explicit publish/unpublish: admin-only POST /api/trust/<ws>/publish and
      /unpublish, each refused without `"confirm": "publish"|"unpublish"`; only an
      answer a named reviewer approved is eligible; published text is the reviewer's
      decision, not the raw suggestion; audited as `trust.publish`/`trust.unpublish`
- [x] 6.4 Console control: admins get Publish/Unpublish per flagged answer (works
      after finalize), behind a `window.confirm` dialog; the public list never
      carries reviewer names or review ids

## Phase 7: Hardening you can do alone
- [x] 7.1 TOTP MFA (stdlib) for admin accounts, with recovery codes
- [x] 7.2 Optional at-rest encryption: real Fernet (cryptography) when installed + EP_AT_REST_KEY; honest no-op + documented limits otherwise
- [x] 7.3 Audit-log export + verify command in the UI
- [x] 7.4 `docs/SECURITY_REVIEW_PACKAGE.md`: architecture, data flows, threat model draft, so an outside reviewer can start fast

## Phase 8: Final
- [B] 8.1 Fresh clone + Docker end-to-end (BLOCKED: Docker unavailable; see BLOCKED.md)
- [x] 8.2 Write `FINAL_REPORT.md`