# STATUS (no secrets)

Updated 2026-12-03.

## Current milestone

**M1 — Focus and a public demo.** Done and visually checked at 1440px and
390px.

## Done

- The web product is focused on security questionnaires. The landing page,
  console, README introduction and API surface do not expose healthcare, energy or
  biotech.
- Non-security CLIs are behind `EP_ENABLE_NON_SECURITY_MODULES` (default OFF).
- `/demo` is opt-in (`EP_DEMO=1`), needs no login, seeds synthetic policies and a
  questionnaire run, and signs the visitor into the `demo` workspace.
- Demo reset cannot delete a real workspace named `demo`; the `demo_seed.json`
  marker is required.
- Demo banner says changes are temporary and links to reset.
- The review queue shows flagged answers; finalize blocks while anything is
  pending.
- Landing page and console share a warm, clean Vanta-inspired visual system.
- Console puts the work panels first and account/billing/admin settings last.
- The workspace heading and work panels lead; account, team and settings follow.
- Mobile runs and team tables stack into cards instead of overflowing.
- The demo seeds and answers in under a second here; a test enforces <30s.
- Review scrolled below the sticky header instead of underneath it.
- Existing tests cover the demo, demo safety, billing, review and finalize.

## Partly done

- **M2:** `.xlsx`, `.docx` and `.csv` questionnaires are read and answers are
  written back. `.xls` and text-based `.pdf` questionnaires, a correction/preview
  step, and preserving original formatting are not implemented.
- **M5:** review queue, roles, audit and blocking export exist. Category
  assignment, email/Slack notifications and due dates do not.
- **M6:** a public workspace trust page exists from approved answers. The
  per-workspace value report, publishing control and our own trust page do not.
- **M7:** self-serve signup, a seeded demo and empty states exist. The measured
  time-to-first-approved-answer flow and onboarding friction list do not.
- **M8:** the synthetic benchmark exists. Real permissioned questionnaires with a
  human answer key do not.

## Not started

- M3 Google Drive connector and the connector interface.
- M4 approved-answer library with sticky reuse and stale marking.
- M6 publishing a trust page with explicit confirm/unpublish controls.
- M7 measured onboarding and friction fixes.

## Blocked / human-only

- Live Stripe end-to-end test and live keys.
- Real LLM provider key and real customer questionnaires.
- Legal entity, DPA, counsel review.
- Off-host backups, restore drill, monitoring/alerting.
- Independent penetration test.
- Google Cloud OAuth app and consent-screen approval for M3.

## Next

1. Start M2: add a preview/correction step before answering, then add text-based
   PDF and `.xls` questionnaire support with clear unsupported-format messages.
2. Collect the permissioned real questionnaires and answer key needed for M8.
3. Keep the demo deployment on `render.yaml` and do not point demo mode at real
   customer data.
