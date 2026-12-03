# Architecture notes

No secrets, customer text or sample answers in this file.

## Runtime shape

Evidence Platform is a standard-library Python application. There is no Node or
frontend build step.

- `server/app.py` — one `ThreadingHTTPServer` with the JSON API, the console HTML,
  the public demo, Stripe billing, auth, audit, health and metrics.
- `server/ui.py` — the landing page, the console page and the browser JavaScript.
  The browser only calls same-origin endpoints and writes text with `textContent`.
- `server/auth.py` — users, roles, scrypt password hashes, sessions, TOTP MFA,
  trusted-header and OIDC SSO, SCIM token storage.
- `server/billing.py` — plans, limits, monthly usage, Trial expiry, Stripe
  Checkout/Portal, and the signed webhook.
- `server/backup.py` — snapshot, restore, prune and retention.
- `core/` — ingest (including built-in PDF text extraction), retrieve, answer,
  compose, verify, review queue, audit, tenant isolation, pipeline.
- `modules/cybersecurity/` — the focused product: questionnaire run, review,
  finalize, evaluation and approved-answer memory.
- `modules/healthcare/`, `modules/energy/`, `modules/biotech/` — other products
  kept in the repo but not exposed in the console. Their CLI entry points require
  `EP_ENABLE_NON_SECURITY_MODULES=1`.

## Main flows

### Answer a questionnaire

`POST /api/questionnaires` or `POST /api/agent/questionnaires` reads the uploaded
file, answers from the workspace policy documents, records the run under
`EP_DATA/tenants/<workspace>/runs/<run_id>/`, writes `answers.xlsx` and returns
the run id. Flagged answers go to the review queue.

### Review and export

`GET /api/runs/<run_id>/review` returns the queue. A reviewer approves, edits or
rejects each item. `POST /api/runs/<run_id>/finalize` refuses while anything is
pending, writes `final.xlsx`, and locks the decisions. Export never happens
before that point.

### Public demo

`GET /demo` is enabled only with `EP_DEMO=1`. It creates a `demo` workspace with
synthetic policies and one seeded run, issues a session for `demo-reviewer`, and
redirects to `/app`. A marker (`demo_seed.json`) proves the workspace was created
by demo mode, so reset cannot delete a real workspace that happens to be named
`demo`. Demo mode is exempt from billing limits, but it uses the same pipeline.

### Billing and quotas

Plans and limits are server-side. The console only receives limits and usage.
Checkout and Portal sessions are created server-side; the browser receives only
the hosted Stripe URL. Plan changes arrive on the signed webhook, never from a
client request. Expired Trial limits block new work; data stays readable.

## UI structure

The landing page (`/` when demo mode is enabled) is a static, server-rendered
page. The console (`/app`) is one page with cards for the work queue, runs,
review, policies, trust center, connectors, billing and account settings. The
browser JavaScript `arrangeSections()` puts work first and account/admin panels
last after sign-in. Mobile tables for runs and team turn into stacked cards below
680px.

## Operational invariants

- Plan limits are checked before work is created.
- Every decision uses the signed-in reviewer, never a request-body reviewer.
- Cookies are `HttpOnly; SameSite=Strict`; cookie-authenticated writes send
  `X-EP-Client: console`.
- Exports are blocked while any flagged answer is pending.
- The audit log is append-only and chain-verifiable.
- No customer document text, secrets or API keys may be logged.
