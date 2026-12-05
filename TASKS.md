# TASKS

## Phase 1: Make it deployable
- [x] 1.1 Dockerfile + `docker-compose.yml`: one command starts the app, data on a mounted volume
- [x] 1.2 All config via env vars; add `.env.example`; fail fast with a clear error on missing required vars
- [x] 1.3 Secure-cookie flag on when `EP_BASE_URL` is https; test it
- [ ] 1.4 `docs/DEPLOY.md`: Fly.io, Render and plain-VPS steps; backup + restore steps
- [B] 1.5 Health check works inside Docker; test with a container smoke script (see BLOCKED.md)

## Phase 2: Accuracy (the real moat)
- [ ] 2.1 Build a larger realistic benchmark: 150+ questions across styles (SIG-lite, CAIQ-like, custom SaaS, HIPAA vendor) with 10+ policy docs. Split into dev and held-out. Freeze held-out.
- [ ] 2.2 Report current baseline on held-out (usable-draft, auto-correct, unsafe, miss) in `docs/ACCURACY.md`
- [ ] 2.3 Improve retrieval on DEV only: question normalization, synonym/acronym expansion (MFA/2FA, SOC 2, RTO/RPO, etc.), better chunking, multi-sentence evidence, section-title boosting
- [ ] 2.4 Add yes/no and "how often/how long" answer-type detection so answers match the question form
- [ ] 2.5 Add an abstain gate: if evidence is weak, route to review. Unsafe must stay 0.
- [ ] 2.6 Re-run held-out once. Record honestly, including failures. If < 80% usable, document the top 10 failure causes and fix on DEV, then re-run.
- [ ] 2.7 Optional LLM drafting path: keep extractive as default; LLM output must still cite a real source sentence or be routed to review (verify citation text exists in the source)

## Phase 3: Sendable experience
- [ ] 3.1 First-run flow: signup, upload policies, upload questionnaire, preview, run, review, finalize, export. No dead ends, clear empty states.
- [ ] 3.2 "Download sample questionnaire + sample policies" button so a visitor can try it in 60 seconds
- [ ] 3.3 Concierge mode: admin can run a questionnaire on behalf of a customer workspace and send a review link
- [ ] 3.4 Review UI polish: show cited sentence next to each answer, keyboard shortcuts for approve/edit, bulk approve for high-confidence items
- [ ] 3.5 "Value report" page: questions answered, auto vs reviewed, estimated hours saved (label as an estimate)
- [ ] 3.6 `docs/DEMO_SCRIPT.md`: a 2-minute screen-recording script

## Phase 4: Format coverage
- [ ] 4.1 DOCX write-back preserving original layout (fill answer cells or paragraphs in place); round-trip test
- [ ] 4.2 PDF with fillable fields: fill in place if feasible; otherwise export a clean answers document and say so in UI
- [ ] 4.3 Scanned PDF: clear error + instructions; no OCR unless a library is already available (do not add heavy deps)

## Phase 5: Team workflow (M5)
- [ ] 5.1 Question categories + reviewer assignment
- [ ] 5.2 Due dates + overdue flag
- [ ] 5.3 Email notifications via SMTP env vars; disabled when unset; tested with a local stub server

## Phase 6: Trust center (M6)
- [ ] 6.1 Publishing controls: choose which approved answers are public; preview before publishing
- [ ] 6.2 Request-access flow for gated documents (NDA gate placeholder, no legal claims)

## Phase 7: Hardening you can do alone
- [ ] 7.1 TOTP MFA (stdlib) for admin accounts, with recovery codes
- [ ] 7.2 Optional at-rest encryption for uploaded policy files (env-var key); document limits honestly
- [ ] 7.3 Audit-log export + verify command in the UI
- [ ] 7.4 `docs/SECURITY_REVIEW_PACKAGE.md`: architecture, data flows, threat model draft, so an outside reviewer can start fast

## Phase 8: Final
- [ ] 8.1 Fresh clone, Docker up, run entire first-run flow end to end, record results
- [ ] 8.2 Write `FINAL_REPORT.md`