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
- Landing page and console share an Apple-like system: white and black with
  grey panels and blue accents, SF Pro typography, tight tracking.
- Console puts the work panels first and account/billing/admin settings last.
- The workspace heading and work panels lead; account, team and settings follow.
- Mobile runs and team tables stack into cards instead of overflowing.
- The demo seeds and answers in under a second here; a test enforces <30s.
- Review scrolled below the sticky header instead of underneath it.
- Existing tests cover the demo, demo safety, billing, review and finalize.
- Tests cover PDF/`.xls` reading, the preview/correction API and preview
  isolation between workspaces.
- A BIFF `.xls` upload is taken through preview/correction into a run in one
  end-to-end API test.

## Partly done

- **M2:** `.xlsx`, `.xls`, `.docx`, `.csv` and text-based `.pdf` questionnaires
  are read. Every upload now opens a preview/correction step: the parsed questions
  can be fixed, removed or added before any answer is drafted, and a run from a
  preview answers the corrected text. Unsupported or scanned files get a clear 400.
  Answers now write back to `.xls` exports (SpreadsheetML) as well as `.xlsx` and
  `.csv`; PDF and `.docx` questionnaires still export as `.xlsx` because their
  original layout cannot be edited safely with the standard library. Original
  questionnaire formatting is not preserved beyond the normalized question text.
- **M3:** `server/drive.py` (list, download, upload), `server/google_oauth.py`
  (code exchange, a 0600 token per workspace, refresh before the access token
  expires, revoke on disconnect) and the connect/status/disconnect routes (501
  until the OAuth app is configured; the connector list marks it not
  configured) exist. A Drive file or folder imports through `google_drive` into
  policies or the editable questionnaire preview, and a finalized run's
  `final.xlsx` uploads back as a new `<source name> — answers.xlsx` (409 until
  the run is finalized; the source name keeps its spaces and em dash). The console has a Google Drive panel (connect via the consent URL, masked account,
  folder browser at `GET /api/connectors/google/files`, import policies, open a
  questionnaire in the preview, disconnect), hidden until the OAuth app is
  configured. `tests/test_google_connector.py` covers the full flow end to end:
  connect → import policy → import a questionnaire into the editable preview →
  correct → run → finalize → push, with the fake Drive recording one `.xlsx`
  upload (`q — answers.xlsx`); isolation, revoke, expiry and the 501/400/409
  failure paths are covered too.
- **M5:** review queue, roles, audit and blocking export exist. Category
  assignment, email/Slack notifications and due dates do not.
- **M6:** a public workspace trust page exists from approved answers. Publishing
  is an explicit, admin-only action per answer (`POST /api/trust/<ws>/publish`
  and `/unpublish`, each refused unless `"confirm"` repeats the action name),
  only an answer a named reviewer approved is eligible, the public page shows
  the reviewer's decision rather than the raw suggestion, both actions are
  audited as `trust.publish`/`trust.unpublish`, and the console asks before an
  answer goes public. `tests/test_trust_publish.py` covers the confirm gate,
  the admin/viewer/reviewer gates, the approval gate, workspace isolation and
  the audit trail. The per-workspace value report and our own trust page do
  not exist.
- **M7:** self-serve signup, a seeded demo and empty states exist. The landing
  page is the public front door in every deployment: its pricing cards read
  their limits from `billing`, an optional display price can be set, and the CTA
  starts a free Trial (the console moved to `/app`). The measured
  time-to-first-approved-answer flow and onboarding friction list do not.
- **M8:** the synthetic benchmark exists. Real permissioned questionnaires with a
  human answer key do not.
- **M4:** approved-answer memory is learned on finalize and reused on the next run (skipping the engine) for paraphrased questions; reused answers are surfaced in the run response, the export (`status = reused`) and the finalize audit entry; entries carry a policy-file hash and are marked stale when their source policy is replaced or its hash changes. Stale entries are excluded from reuse and from the trust center.

## Not started

- M7 measured onboarding and friction fixes.

## Blocked / human-only

- Live Stripe end-to-end test and live keys.
- Real LLM provider key and real customer questionnaires.
- Legal entity, DPA, counsel review.
- Off-host backups, restore drill, monitoring/alerting.
- Independent penetration test.
- Google Cloud OAuth app and consent-screen approval for M3.

## Next

1. Preserve original questionnaire formatting on export, or write answers back
   into the uploaded PDF/`.xls` instead of a new `.xlsx`.
2. M3 is complete through step 7 (console panel and end-to-end API test). The
   remaining blocker is the human-only Google Cloud OAuth app and consent screen;
   the file-by-file outline and step status are in `docs/M3_GOOGLE_DRIVE.md`.
3. Collect the permissioned real questionnaires and answer key needed for M8.
4. Keep the demo deployment on `render.yaml` and do not point demo mode at real
   customer data.
