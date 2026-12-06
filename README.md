# Evidence Platform

Run tests: `bash run_tests.sh`   Demo: `python3 -m core.cli demo`

Answers security questionnaires from your **own policy documents**, citing the exact
sentence behind every draft and holding anything it cannot support for a human. Nothing
is exported until a named person approves every flagged answer.

## Web console

```bash
EP_ADMIN_TOKEN="$(openssl rand -base64 32)" EP_DATA=/srv/ep/data \
  python3 -m server.app --port 8080
```

Create a workspace once (admin only). The response holds the owner's one-time password:

```bash
curl -sS -X POST localhost:8080/api/workspaces \
  -H "X-Admin-Token: $EP_ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"acme","admin_user":"owner","admin_name":"Ada Lovelace"}'
```

Open http://localhost:8080 and sign in with the workspace, username and that password.

### Public demo (opt-in)

For a shareable link, run a dedicated demo deployment with `EP_DEMO=1`:

```bash
EP_DEMO=1 EP_DATA=/srv/ep-demo python3 -m server.app --port 8080
```

`/` serves a simple landing page, `/demo` creates a seeded workspace and signs the
visitor in, and `/app` is the console. The demo tenant is named `demo` and is seeded
with sample policies and a questionnaire run that has real gaps waiting for review.
It resets after `EP_DEMO_RESET_HOURS` (default 24); `/demo?reset=1` forces a reset.
Use a dedicated data directory: enabling demo mode gives anyone who can reach the URL
a reviewer session for the `demo` workspace. Never point it at real customer data.

Demo mode only resets a `demo` workspace that it created itself. The workspace carries
a `demo_seed.json` marker with `managed_by: evidence-platform-demo`; if a workspace
named `demo` exists without that marker, `/demo` and `?reset=1` refuse with `403` and
leave the workspace untouched.

### Permanent public demo

[`render.yaml`](render.yaml) is the smallest deploy config: it builds the existing
Dockerfile as one free Render web service with a generated admin token and no database
or disk. Merge the branch, then create a Render Blueprint from the repository (or point
the Blueprint at this branch). The service gets an `onrender.com` HTTPS URL; Render
routes to the port in `PORT`.

Demo data is intentionally disposable: with no disk, a restart re-seeds `/demo` on the
next visit. Free Render services sleep when idle, so the first visit can take a few
seconds; change `plan` to `starter` for always-on.

### Plans and billing

Every workspace starts on a monthly **Trial** and is limited server-side:

| Plan | Questions / month | Seats | Agent runs / month |
| --- | --- | --- | --- |
| Trial | 25 | 3 | 10 |
| Team | 500 | 10 | 200 |
| Business | 5,000 | 50 | 2,000 |

The landing page at `/` is the public front door in every deployment (the
console is at `/app`). Its pricing cards read these limits from the code and
link straight to a free Trial; set `EP_DISPLAY_PRICE_TEAM` and
`EP_DISPLAY_PRICE_BUSINESS` (for example `$79`) to show a monthly price,
otherwise a card says the price is confirmed on Stripe's checkout page.

Limits are enforced where the work happens, not in the browser: a questionnaire
upload is checked against the question and agent-run allowance before any answer is
drafted (HTTP `402` with the plan, the limit and an upgrade hint), and adding a user
is checked against the seat count. Usage is recorded per calendar month (UTC) next to
the workspace's other state, so it survives a restart on durable storage.

The Trial is time-limited: a new workspace gets its free allowance for 14 days,
then new questions, agent runs and users are blocked with `402` and the console
says when the Trial ended. Existing data stays readable and exportable, and a paid
subscription is never affected by the Trial date. Set `EP_TRIAL_DAYS` to change the
length (`0` ends the Trial immediately).

Paid plans are Stripe subscriptions created server-side; the browser only receives the
hosted Checkout URL, and card details never touch this app. Plan changes arrive on the
signed webhook, never from a client request.

```bash
EP_STRIPE_SECRET_KEY=sk_live_...            # Stripe secret key
EP_STRIPE_PRICE_TEAM=price_...              # recurring price for Team
EP_STRIPE_PRICE_BUSINESS=price_...          # recurring price for Business
EP_STRIPE_WEBHOOK_SECRET=whsec_...          # signing secret for the endpoint below
EP_PUBLIC_URL=https://app.example.com       # used for Stripe return URLs
```

Point the Stripe webhook at `POST /api/stripe/webhook` and subscribe it to
`checkout.session.completed`, `customer.subscription.updated` and
`customer.subscription.deleted`. Events are verified with the `Stripe-Signature` HMAC
and a 5-minute tolerance; an unsigned or tampered event is rejected with `400`. A
cancelled, unpaid or expired subscription falls back to Trial limits while the
workspace's data stays intact; resubscribing restores the paid plan.

`GET /api/billing` returns the plan, limits, usage and whether Checkout is configured;
`POST /api/billing/checkout` (admin) starts a subscription and
`POST /api/billing/portal` (admin) opens Stripe's customer portal. The console shows
all of this under **Plan and usage**. Plan allowances can be tuned per deployment
without a code change: `EP_LIMIT_<PLAN>_QUESTIONS`, `EP_LIMIT_<PLAN>_SEATS`,
`EP_LIMIT_<PLAN>_AGENT_RUNS` (for example `EP_LIMIT_TRIAL_QUESTIONS=50`).

### Taking billing live (Stripe)

Do this once, in Stripe **test mode** first, then repeat in live mode.

1. **Create two Products** in the Stripe dashboard (Products → Add product):
   - `Evidence Platform — Team` with a recurring monthly price.
   - `Evidence Platform — Business` with a recurring monthly price.
   Copy each `price_...` id.
2. **Activate the Customer Portal** (Settings → Billing → Customer portal): enable
   cancel, plan change and payment-method update. The console's *Manage billing*
   button opens it; without this step portal sessions fail.
3. **Create the webhook endpoint** (Developers → Webhooks → Add endpoint):
   - URL: `https://<your-host>/api/stripe/webhook` (no trailing slash).
   - Events: `checkout.session.completed`, `customer.subscription.created`,
     `customer.subscription.updated`, `customer.subscription.deleted`.
     (`customer.subscription.created` is optional but harmless and handled.)
   - Copy the signing secret (`whsec_...`).
4. **Enable customer emails** (Settings → Emails) for receipts and dunning, or
   configure Stripe Tax if you charge VAT/sales tax (then set tax behavior on the
   prices; Checkout passes the price through unchanged).
5. **Set the env vars** in the host (Render dashboard for `render.production.yaml`):

   ```bash
   EP_STRIPE_SECRET_KEY=sk_test_...   # sk_live_... in production
   EP_STRIPE_PRICE_TEAM=price_...
   EP_STRIPE_PRICE_BUSINESS=price_...
   EP_STRIPE_WEBHOOK_SECRET=whsec_...
   EP_PUBLIC_URL=https://app.example.com
   ```

   `EP_PUBLIC_URL` drives Stripe's return URLs; without it they fall back to the
   request `Host`, which is wrong behind a proxy.
6. **Enroll MFA for at least one admin** — `POST /api/billing/checkout` requires an
   admin with MFA enrolled (`403 mfa_required` otherwise).
7. **Test end to end** with Stripe's test cards (`4242 4242 4242 4242`), then
   `stripe trigger` or the dashboard's *Send test webhook*. Verify the workspace
   moves to Team/Business, that a canceled subscription falls back to Trial
   limits, and that resubscribing restores the paid plan.
8. **Switch to live keys** (`sk_live_...`, a live-mode webhook endpoint and its
   `whsec_...`) and redeploy. Live and test webhooks are separate endpoints.

Notes:

- Checkout starts a subscription; **changing or canceling a plan happens in the
  portal** (`POST /api/billing/portal`), not by creating a second Checkout session.
- Plan state changes only through the signed webhook. A client request can never
  set a plan, and an unsigned or tampered event is rejected with `400`.
- `past_due` subscriptions keep their paid allowance during Stripe's retry window;
  `canceled`, `unpaid` and `incomplete_expired` fall back to Trial limits while
  the workspace's data stays intact.
- Usage resets per calendar month (UTC). Trial length is `EP_TRIAL_DAYS` (default 14).

### Production deploy

[`render.production.yaml`](render.production.yaml) is the paid, durable variant: a
starter service with a persistent disk mounted at `/data` (where `EP_DATA`,
`EVIDENCE_HOME` and `EP_MEMORY_DIR` already point in the image), no demo mode, and the
Stripe secrets entered in the Render dashboard rather than the repo. Use it for
customer data; the free [`render.yaml`](render.yaml) stays for the public demo, whose
data is deliberately disposable.

Then:

1. **Upload policy documents** (.md .txt .csv .docx .pdf). Answers may only cite them.
2. **Upload a questionnaire** (.xlsx .docx .csv) and run it.
3. **Review every flagged answer.** Approve, reject or edit; each decision is recorded
   against the signed-in account in a tamper-evident audit log.
4. **Finalize and export.** Every flagged answer must be decided first; finalizing
   locks the run, so later decisions are refused and an export cannot drift from the
   decisions that produced it.

Admins manage the team under **Team**: add reviewers (upload, run, decide, finalize),
viewers (read and download only) or more admins, change a role, reset a password,
disable a user, and download the workspace audit log (last 1,000 entries plus an
integrity result for the whole chain). Password resets, disabling and role changes take
effect on sessions that are already open; the last active admin cannot be demoted or
disabled. Any signed-in user can change their own password under **Your account**, which
signs out their other sessions. A workspace admin can delete the whole workspace from
the API (`DELETE /api/workspace`).

### Accounts, roles and sessions

- Passwords are scrypt hashes; sessions are random tokens stored as SHA-256 digests,
  sent as an `HttpOnly; SameSite=Strict` cookie (or a bearer session token for scripts),
  and expire after `EP_SESSION_TTL_HOURS` (default 12).
- The reviewer on a decision is the signed-in user. A `reviewer` field in a request
  body is ignored, so nobody can approve as someone else.
- Sign-in is throttled per IP (`EP_RATE_LOGIN`, default 30 per 15 minutes) and per
  account (`EP_RATE_LOGIN_ACCOUNT`, default 10 per 15 minutes), so a team behind one
  proxy address does not share a single lockout budget.
- Cookie-authenticated writes must send `X-EP-Client: console` (the console does); it is
  the CSRF control, so it does not depend on the proxy keeping `Host` intact.
- `GET /api/me`, `POST /api/me/password`, `GET|POST /api/users`,
  `POST /api/users/<user>/{password,disable,role}`, `GET /api/metrics`, `GET /api/audit`
  (admins), `POST /api/login`, `POST /api/logout`.
- Creating a workspace whose users file is missing, or has no active admin, repairs it
  once by creating or restoring the owner account — that is the upgrade path from the
  old shared-token workspaces.

## Operations

- **Backups:** a snapshot of `EP_DATA` (plus the review queue and approved-answer
  memory) is written to `EP_DATA/backups` daily, `EP_BACKUP_KEEP` kept (default 7).
  `python3 -m server.backup backup|list|restore|prune`; restore refuses a non-empty
  target without `--force`. Set `EP_BACKUP_OFFHOST_DIR` to copy each snapshot to a
  separate host or mount and drill the copy automatically. Round trip is covered by tests.
- **Retention:** `EP_RETENTION_DAYS` deletes old runs (`0` keeps everything);
  `python3 -m server.backup prune --days N --dry-run` previews it.
- **Health:** `GET /api/health` checks the data and engine directories are writable and
  users are readable, and returns 503 when they are not.
- **Metrics:** `GET /api/metrics` (admin) — `process` counters (requests, errors, runs,
  answers, logins, failed logins, uptime, backups kept) and `workspace` counts (runs on
  disk, finalized runs, members).
- **Logs:** `EP_DATA/access.log`, one line per request with time, IP, method, path,
  status, workspace, user, duration, request id (also returned as `X-Request-Id`) and
  size. Rotated at 10 MB. No query strings, tokens or answer text.
- **Rate limits:** per IP (`EP_RATE_IP`, 300/min), per workspace (`EP_RATE_TENANT`,
  120/min), sign-in attempts (`EP_RATE_LOGIN`, 30 per 15 min per IP and
  `EP_RATE_LOGIN_ACCOUNT`, 10 per 15 min per account), password-reset requests
  (`EP_RATE_PASSWORD_RESET`, 5 per 15 min per IP and
  `EP_RATE_PASSWORD_RESET_ACCOUNT`, 3 per 15 min per account) and reset confirmations
  (`EP_RATE_PASSWORD_RESET_CONFIRM`, 10 per 15 min per IP). A permission
  denial or an expired session is never counted as a failed sign-in, so a shared
  address or a stale tab cannot lock itself out.
- **Proxy:** `EP_TRUST_PROXY=1` and `EP_PROXY_HOPS` (the client is the nth entry from
  the right of `X-Forwarded-For`); set `X-Forwarded-Proto: https` so cookies are
  `Secure` and HSTS is sent.

See [docs/RUNBOOK.md](docs/RUNBOOK.md) for deploy, restore drills, monitoring and
incident response.

## Agent workflow

`POST /api/agent/questionnaires` accepts the same questionnaire upload as
`POST /api/questionnaires`, but runs it through the vertical agent instead of the
extractive pass. The pipeline is **plan → retrieve → draft → critique → route**:

1. Plan the question (yes/no or open, plus a security domain).
2. Retrieve candidate policy passages.
3. Draft from the strongest passage. With an LLM configured, the model is told to use
   only that evidence and to return `NOT_SUPPORTED` when it cannot answer; without an
   LLM, the deterministic extractive draft is used.
4. Check the draft. A generated draft is checked again, and a failed check forces
   human review.
5. Route to auto-answer or the review queue. There is no auto-send: a named human must
   still decide every flagged answer before export.

Every result carries an `agent` trace with the plan, retrieved passage count, draft
mode, critique outcome and route reason. The console's **Run agent** button uses this
endpoint. Configure the model under **Workspace settings → LLM provider**; the same
provider, `EP_LLM_LOCAL_ONLY` and export fields apply.

This is the vertical automation layer, not a general-purpose agent: it has no browser,
no outbound email tool and no customer-facing send action.

## Accuracy evidence

`python3 -m bench.run_bench --report bench/REPORT.md` runs 55 synthetic questions
against 6 synthetic policy documents and reports per-category auto-correct, drafts,
misses and unsafe auto-answers, plus auto-coverage and false-answer rate. The run fails
if any unsafe auto-answer appears. [bench/REPORT.md](bench/REPORT.md) is the last
measured run — it is a test of the pipeline, **not** evidence against real customer
questionnaires, which have never been run through it.

Add `--agent` to measure the five-stage agent on the same questions and print it
beside the standard pipeline; `--agent-llm mock|local|hosted` selects the drafting
provider. On the current corpus the agent adds the plan/critique/route trace and
review reasons but no extra auto-coverage: both pipelines share the same retrieval,
compose and check code, so routing alone cannot widen it. Real gains have to come
from better evidence or a real model, which this corpus cannot demonstrate.

The hosted drafting path is exercised without a key by `tests/test_agent_hosted.py`,
which points `EP_LLM_PROVIDER=hosted` at a loopback OpenAI-compatible stub and
asserts the request contract, a grounded LLM draft that is auto-approved, the
`NOT_SUPPORTED` fallback, and that a 401 stays in review instead of auto-passing.

## Security and legal

- [docs/SECURITY.md](docs/SECURITY.md) — trust boundary, threat table, what is
  deliberately not claimed, hardening checklist, disclosure contact.
- [docs/legal/TERMS.md](docs/legal/TERMS.md),
  [PRIVACY.md](docs/legal/PRIVACY.md), [DPA.md](docs/legal/DPA.md),
  [SUBPROCESSORS.md](docs/legal/SUBPROCESSORS.md) — **drafts for a lawyer**, not
  publishable legal documents.

## What this is not

- Not a certification, audit opinion or guarantee that an answer is correct. Every
  export is a draft a named human approved; approve/reject/edit is recorded in a
  tamper-evident audit log.
- SSO (trusted-header and OIDC authorization-code login), TOTP MFA, SCIM v2
  provisioning, emailed password reset and Stripe billing are implemented. Webhooks
  are signed (HMAC-SHA256) and retried with a dead-letter log. Self-serve signup
  creates a Trial workspace; a paid plan requires the Stripe keys above to be set.
  Users can reset their own password by email or change it in the console, and an
  admin can reset one for them.
- No independent penetration test or security certification. The threat model is a
  design review, not a third-party test.
- The legal drafts are not reviewed by counsel, and the operator's entity name,
  support address and jurisdiction are still placeholders.
- No at-rest encryption, no off-host backup, no multi-region failover, no external
  error tracking or alerting. The daily snapshot lives on the same disk unless you
  copy it elsewhere.
- Real customer questionnaires have not been tested; accuracy evidence is synthetic.
- Keep synthetic or non-sensitive data only until a DPA is signed and a restore drill
  has been run.

## Module B (Cybersecurity) - the web product

Answer a questionnaire:
`python3 -m modules.cybersecurity.cli run CLIENT POLICY_FOLDER questions.csv answers.csv`
Review: `... review CLIENT` then `approve|reject|edit CLIENT ID`; export: `... finalize CLIENT answers.csv final.csv`
Accuracy check (weekly): `python3 -m modules.cybersecurity.cli eval --log`

## AI check (optional, off by default)

A yes/no check asks a model whether one evidence sentence really answers the question.
Provider modes (`EP_LLM_PROVIDER`, or `hosted` when only `EP_LLM_URL` is set):
- `off` (default): no model calls.
- `mock`: deterministic in-process stand-in; no network; tests and demos only.
- `local`: OpenAI-compatible endpoint on this machine; the URL must be loopback.
- `hosted`: OpenAI-compatible endpoint over the network.

`EP_LLM_LOCAL_ONLY=1` refuses any non-loopback endpoint, so a run stays on this machine.
Every run response reports `verify.status` (`ok` / `failed` / `off`) with counts by
failure reason, and every export carries `provider_mode`, `local_only`, a
per-answer `verification` value (`pass`, `off`, `fail:<reason>`, `error:<reason>`) and
the `reviewer` who approved or edited each flagged answer.
A failed check never passes an answer: it is clamped to human review.
Timeouts and retries: `EP_LLM_TIMEOUT` seconds per attempt (default 30) and
`EP_LLM_RETRIES` attempts (default 3); only 429, 5xx, timeout and connection
errors are retried, other HTTP errors fail immediately with their status.

## Other modules (CLI only, disabled by default)

Modules A, C and D are outside the focused web product and are not visible in the
console. Their commands work only when an operator sets
`EP_ENABLE_NON_SECURITY_MODULES=1`; otherwise the CLI prints a short disabled
message and exits.

### Module A (Healthcare) - SYNTHETIC data only

Draft an appeal: `python3 -m modules.healthcare.cli appeal CLIENT POLICY_FOLDER denial.txt [--facts facts.txt]`
Accuracy check: `python3 -m modules.healthcare.cli eval --log`
Review queue: `python3 -m modules.cybersecurity.cli review CLIENT`

### Module C (Energy / CloseLoop Pro)

Quote from a bill: `python3 -m modules.energy.cli quote CLIENT "Smith house" --bill-file bill.txt --state AZ --pdf quote.pdf`
Quote from usage: `... quote CLIENT NAME --kwh-year 10800 --psh 5 --rate 0.15 [--battery-kw 2 --battery-hours 10]`
Projects: `... projects CLIENT` | `... show CLIENT P-0001` | `... status CLIENT P-0001 sent|won|lost`
Accuracy check: `python3 -m modules.energy.cli eval --log`
Default prices, sun hours and rates are APPROXIMATE samples: set your own before quoting real customers.

### Module D (Biotech research evidence finder)

Finds and cites published research. Never gives medical, dosing or treatment advice.
Ask: `python3 -m modules.biotech.cli ask CLIENT PAPERS_FOLDER "your question"`
Fetch open-access papers: `python3 -m modules.biotech.cli fetch "kinase inhibitor" ~/papers --max 5`
Accuracy check: `python3 -m modules.biotech.cli eval --log`

## PDF notes

PDF text is read with `pdftotext` when poppler is installed, and otherwise with a
built-in extractor for text-based PDFs. Scanned PDFs need OCR, which is not supported:
the upload is rejected with a clear message rather than silently ingesting nothing.
