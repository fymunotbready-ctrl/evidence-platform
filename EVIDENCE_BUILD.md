# EVIDENCE PLATFORM: BUILD HARNESS

Put this file in the repo root. Kickoff prompt for the agent:

> Read EVIDENCE_BUILD.md completely. Follow the LOOP in it exactly. Do not stop, do not ask me questions, do not summarize and wait. Keep going until every task is checked or blocked. Resume from TASKS.md if context resets.

---

## 1. MISSION

Turn Evidence Platform from "works on my machine" into a product I can send a buyer as a **live link**: upload a real security questionnaire, get cited answers, review, approve, export.

Goal: a company can use it for real work and trust the output.

## 2. DEFINITION OF DONE (each item must be proven by command output)

- [ ] `python3 -m unittest discover -s tests` passes, with more tests than the current 321
- [ ] App runs from one command (Docker) with persistent data and HTTPS-ready cookies
- [ ] Benchmark on a **held-out** question set reports: usable-draft rate >= 80%, unsafe answers = 0 (unsafe = confident answer not supported by the cited sentence)
- [ ] A new user can go from signup to exported `final.xlsx` in under 5 minutes using only the UI
- [ ] DOCX questionnaires export back to DOCX with original layout kept
- [ ] `docs/DEPLOY.md` lets a non-expert deploy it in under 30 minutes
- [ ] `FINAL_REPORT.md` lists what works, what was tested, what was NOT tested

## 3. THE LOOP (repeat until stop condition)

1. Read `TASKS.md` (create it from Section 6 if missing) and `PROGRESS.md`.
2. Take the FIRST unchecked task. Only one at a time.
3. Write the test or acceptance check FIRST. Watch it fail.
4. Implement the smallest change that makes it pass.
5. Run the FULL test suite. Paste the real output tail into `PROGRESS.md`.
6. If it fails, fix it. After 5 failed attempts on the same task: write why in `BLOCKED.md`, mark the task BLOCKED, move on.
7. Refactor only if tests stay green.
8. Check the box in `TASKS.md`, append one line to `PROGRESS.md`, `git commit` with a clear message.
9. Go to step 1.

**STOP CONDITION:** every task is checked or BLOCKED, the Definition of Done was verified once more from scratch, and `FINAL_REPORT.md` is written. Not before.

## 4. HARD RULES (breaking these = failure)

- Never mark a task done without running it and pasting the output.
- Never weaken, delete or skip a test to make it pass. Never hardcode benchmark answers.
- Never tune the system on the held-out set. Split data into dev and held-out once, then freeze held-out.
- Never claim "secure", "compliant", "certified" or "100% accurate" anywhere (docs, UI, README). Say only what tests prove.
- Never invent customers, testimonials, or metrics.
- Never touch human-only items (Section 7). Write exact steps in `NEEDS_HUMAN.md` and continue.
- Standard library only for core flows unless a task says otherwise. Keep it simple.
- Small commits. The session can die at any time; the repo must always be in a working state.
- Do not stop to report, ask permission, or celebrate. Next task.

## 5. CONTEXT HYGIENE (free-tier agent)

- Re-read `TASKS.md` and `PROGRESS.md` at the start of every loop; trust files, not memory.
- Open only the files the current task needs.
- If you are unsure what to do next: pick the first unchecked task.

## 6. TASKS (in priority order)

### Phase 1: Make it deployable
- [ ] 1.1 Dockerfile + `docker-compose.yml`: one command starts the app, data on a mounted volume
- [ ] 1.2 All config via env vars; add `.env.example`; fail fast with a clear error on missing required vars
- [ ] 1.3 Secure-cookie flag on when `EP_BASE_URL` is https; test it
- [ ] 1.4 `docs/DEPLOY.md`: Fly.io, Render and plain-VPS steps; backup + restore steps
- [ ] 1.5 Health check works inside Docker; test with a container smoke script

### Phase 2: Accuracy (the real moat)
- [ ] 2.1 Build a larger realistic benchmark: 150+ questions across styles (SIG-lite, CAIQ-like, custom SaaS, HIPAA vendor) with 10+ policy docs. Split into dev and held-out. Freeze held-out.
- [ ] 2.2 Report current baseline on held-out (usable-draft, auto-correct, unsafe, miss) in `docs/ACCURACY.md`
- [ ] 2.3 Improve retrieval on DEV only: question normalization, synonym/acronym expansion (MFA/2FA, SOC 2, RTO/RPO, etc.), better chunking, multi-sentence evidence, section-title boosting
- [ ] 2.4 Add yes/no and "how often/how long" answer-type detection so answers match the question form
- [ ] 2.5 Add an abstain gate: if evidence is weak, route to review. Unsafe must stay 0.
- [ ] 2.6 Re-run held-out once. Record honestly, including failures. If < 80% usable, document the top 10 failure causes and fix on DEV, then re-run.
- [ ] 2.7 Optional LLM drafting path: keep extractive as default; LLM output must still cite a real source sentence or be routed to review (verify citation text exists in the source)

### Phase 3: Sendable experience
- [ ] 3.1 First-run flow: signup, upload policies, upload questionnaire, preview, run, review, finalize, export. No dead ends, clear empty states.
- [ ] 3.2 "Download sample questionnaire + sample policies" button so a visitor can try it in 60 seconds
- [ ] 3.3 Concierge mode: admin can run a questionnaire on behalf of a customer workspace and send a review link
- [ ] 3.4 Review UI polish: show cited sentence next to each answer, keyboard shortcuts for approve/edit, bulk approve for high-confidence items
- [ ] 3.5 "Value report" page: questions answered, auto vs reviewed, estimated hours saved (label as an estimate)
- [ ] 3.6 `docs/DEMO_SCRIPT.md`: a 2-minute screen-recording script

### Phase 4: Format coverage
- [ ] 4.1 DOCX write-back preserving original layout (fill answer cells or paragraphs in place); round-trip test
- [ ] 4.2 PDF with fillable fields: fill in place if feasible; otherwise export a clean answers document and say so in UI
- [ ] 4.3 Scanned PDF: clear error + instructions; no OCR unless a library is already available (do not add heavy deps)

### Phase 5: Team workflow (M5)
- [ ] 5.1 Question categories + reviewer assignment
- [ ] 5.2 Due dates + overdue flag
- [ ] 5.3 Email notifications via SMTP env vars; disabled when unset; tested with a local stub server

### Phase 6: Trust center (M6)
- [ ] 6.1 Publishing controls: choose which approved answers are public; preview before publishing
- [ ] 6.2 Request-access flow for gated documents (NDA gate placeholder, no legal claims)

### Phase 7: Hardening you can do alone
- [ ] 7.1 TOTP MFA (stdlib) for admin accounts, with recovery codes
- [ ] 7.2 Optional at-rest encryption for uploaded policy files (env-var key); document limits honestly
- [ ] 7.3 Audit-log export + verify command in the UI
- [ ] 7.4 `docs/SECURITY_REVIEW_PACKAGE.md`: architecture, data flows, threat model draft, so an outside reviewer can start fast

### Phase 8: Final
- [ ] 8.1 Fresh clone, Docker up, run entire first-run flow end to end, record results
- [ ] 8.2 Write `FINAL_REPORT.md`

## 7. HUMAN-ONLY ITEMS (never attempt; write steps into `NEEDS_HUMAN.md`)

Google Cloud OAuth app, Stripe live keys + webhook, real LLM API key, real customer questionnaires, legal entity/DPA/counsel review, hosting account, domain, independent penetration test, off-host backup storage.

## 8. ONE TRUTH ABOUT ACCURACY

Benchmark numbers on synthetic data are not proof of real-world accuracy. Report them as "on our benchmark". Real accuracy needs real questionnaires from the human. When Phase 2 is done, add to `NEEDS_HUMAN.md`: "Run 5 real questionnaires through and report misses."
