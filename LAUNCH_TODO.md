# Launch to-do list (everything left is human, a key, or a third party)

The code is done as far as one person can take it without accounts, money or
lawyers. Everything below is the remaining work, in the order I would do it.
Each step says exactly what to tap or type (you never need to touch the code).

Legend: **[you]** = you must do it (no code can), **[paid]** = costs money.

---

## Phase 0 — the demo you already have (do this first, 2 minutes)

1. **[you]** On your phone, pull the latest code and restart the demo:
   ```bash
   cd ~/evidence-platform
   git pull
   pkill -f "python3 -m server.app"
   export EP_ADMIN_TOKEN="$(cat ~/.ep-admin-token 2>/dev/null || echo CHANGE-ME-$(openssl rand -hex 16))"
   echo "$EP_ADMIN_TOKEN" > ~/.ep-admin-token
   export EP_DATA="$HOME/evidence-data"
   export EP_DEMO=1
   nohup python3 -m server.app > $HOME/evidence.log 2>&1 &
   sleep 2
   curl -fsS http://127.0.0.1:8080/api/health; echo
   ```
   It should print `"ok": true`. If it does not, read the last lines of
   `$HOME/evidence.log`.
2. **[you]** Start the public link:
   ```bash
   ssh -o ServerAliveInterval=60 -o StrictHostKeyChecking=no -R 80:localhost:8080 nokey@localhost.run
   ```
   Copy the `https://….lhr.life` URL it prints. Leave that terminal open; the
   link dies when it closes.
   This is a *demo* link, not your public address. On the free tier the name
   rotates (so a URL you shared stops working) and free tunnels share one speed
   pool, which is the `burst` bar you see. **Keep the name between reconnects:**
   generate an SSH key (`ssh-keygen -t ed25519`), add the `.pub` at
   <https://admin.localhost.run>, then drop `nokey@` and use your account name:
   ```bash
   ssh -o ServerAliveInterval=60 -R 80:localhost:8080 YOUR-USER@localhost.run
   ```
   You still have to leave the tunnel open, and Termux sleeping kills it.
   **To actually publish (a URL customers keep), use Render below — not the tunnel.**
3. **[you]** Open the link on a laptop, tap **"Start your free trial"**, then
   check the Pricing section shows Trial `$0`, Team, Business.
4. **[you]** In the console: upload a questionnaire, run it, approve the one
   flagged answer, tap **Finalize and export**, open the `.xlsx`.
   Then, as an admin, tap **Publish to trust center** on that answer, confirm
   the dialog, open `/trust/<your-workspace>` — the answer is public.
   Tap **Unpublish from trust center**, confirm, reload: it is gone.
   That is M6 working end to end.

This is the demo that proves the product. Everything after here turns it into a
business.

### The permanent public URL (do this once, free)

The phone tunnel can never be your public address: it is bound to one sleep-prone
terminal and its free name rotates. Publish the app instead:

1. **[you]** Push the repo (already done) and go to <https://dashboard.render.com>
   → **New → Blueprint**, pick this repository. Render reads `render.yaml`, which
   already asks for a free Docker web service with `/api/health` as its check.
2. **[you]** Approve the Blueprint. Your URL is
   `https://exhibit-demo-hrxo.onrender.com` (Render may append a short
   random suffix like `-hrxo` if the plain name is taken; use the exact URL
   shown in your Render dashboard) and
   it stays the same across deploys and restarts.
3. **[you]** Open `https://exhibit-demo-hrxo.onrender.com/api/health`; it
   must say `"ok": true`. The first load after a quiet spell takes ~1 minute
   (free services sleep), then it is fast.

That URL works even when your phone is off, and it is the one to give to anyone.
The free plan keeps data in `/tmp`, so the demo workspace is re-seeded and resets
on deploy — fine for trying the product, **not for real customers**. For real
customers switch to `render.production.yaml` (Starter plan, 10 GB persistent
disk), set the Stripe keys there, and use that URL as `EP_PUBLIC_URL`.

---

## Phase 1 — billing (Stripe) — *the only thing between you and money*

1. **[you] [paid]** Create a Stripe account (or use an existing one) at
   <https://dashboard.stripe.com/register>. Start in **Test mode**.
2. **[you]** In Stripe → **Product catalog → Add product**:
   - Product **"Team"**, price **$79**, recurring **monthly**.
   - Product **"Business"**, price **$199**, recurring **monthly**.
   Copy each **price id** (`price_…`), not the product id.
3. **[you]** In Stripe → **Developers → Webhooks → Add endpoint**:
   - URL: `https://YOUR-REAL-DOMAIN/api/stripe/webhook` (must be the public
     HTTPS name customers use, not the `.lhr.life` tunnel).
   - Events: `checkout.session.completed`, `customer.subscription.created`,
     `customer.subscription.updated`, `customer.subscription.deleted`.
   - Copy the **signing secret** (`whsec_…`).
4. **[you]** In Stripe → **Settings → Billing → Customer portal**: enable
   cancel, plan change and payment-method update.
5. **[you]** Set the five variables on the host (Termux export or Render env):
   ```bash
   export EP_STRIPE_SECRET_KEY='sk_test_…'
   export EP_STRIPE_PRICE_TEAM='price_…'
   export EP_STRIPE_PRICE_BUSINESS='price_…'
   export EP_STRIPE_WEBHOOK_SECRET='whsec_…'
   export EP_PUBLIC_URL='https://YOUR-REAL-DOMAIN'
   ```
   Then restart the app the same way as step 0.1.
6. **[you]** End-to-end test in test mode:
   - sign up a fresh workspace, go to Billing, tap **Upgrade to Team**;
   - pay with card `4242 4242 4242 4242`, any future date, any CVC;
   - Stripe → Webhooks → your endpoint → **Send test event** for each of the
     four events, confirm each returns 2xx;
   - check `/api/billing` shows plan `team` and 500 questions;
   - in the Stripe portal, cancel → `/api/billing` falls back to Trial limits;
     resubscribe → back to Team.
7. **[you]** Repeat step 6 with **live keys**. Leave the test webhook endpoint
   in place but create a **separate live endpoint** with its own secret.
8. **[you]** Optional: set the pricing card labels you advertise:
   `EP_DISPLAY_PRICE_TEAM='$79'`, `EP_DISPLAY_PRICE_BUSINESS='$199'`.

Until step 7 passes, the console's Billing panel returns a clear "Stripe is not
configured" error and nobody is charged — that is deliberate.

---

## Phase 2 — sign in with Google (Gmail / Drive) — *the "import from Drive" demo*

1. **[you]** Go to <https://console.cloud.google.com> → create a project.
2. **[you] [paid]** Enable **Google Drive API** for it (free quota is enough to
   start; billing may be required by Google).
3. **[you]** **APIs & Services → OAuth consent screen**: External, app name
   `Exhibit`, your support email, scopes `drive.file`.
   Add yourself as a test user while the app is unverified.
4. **[you]** **Credentials → Create credentials → OAuth client ID → Web
   application**:
   - Authorised redirect URI: `https://YOUR-REAL-DOMAIN/app`
     (the connector sends you back to the console).
   Copy the **client id** and **client secret**.
5. **[you]** Set and restart:
   ```bash
   export EP_GOOGLE_CLIENT_ID='….apps.googleusercontent.com'
   export EP_GOOGLE_CLIENT_SECRET='…'
   export EP_GOOGLE_REDIRECT_URI='https://YOUR-REAL-DOMAIN/app'
   ```
6. **[you]** Walk the real flow once: console → **Connectors → Connect Google
   Drive** → consent → pick a folder → import one policy and one questionnaire →
   correct → run → finalize → **Push answers** → check Drive shows
   `<source name> — answers.xlsx`.
7. **[you]** Then **Disconnect** and confirm the token is gone; wait for an
   expiry and confirm refresh still works.

---

## Phase 3 — the AI drafting (optional but this is the pitch)

1. **[you] [paid]** Pick a provider (OpenAI, Groq, a local llama.cpp server, …).
2. **[you]** Keep the key server-side only:
   ```bash
   export EP_LLM_PROVIDER='hosted'          # or 'local' for on-prem/loopback
   export EP_LLM_URL='https://api.openai.com/v1'
   export EP_LLM_MODEL='gpt-4o-mini'        # whichever model you pay for
   export EP_LLM_API_KEY='sk-…'
   ```
   `off` (the default) is safe and honest: answers come from your policies and
   from approved-answer memory, with no model involved.
3. **[you]** Run the benchmark against your key and read the report:
   ```bash
   cd ~/evidence-platform
   python3 -m bench.run_bench --agent --agent-llm hosted
   sed -n '1,80p' bench/REPORT.md
   ```
   You should see `UNSAFE=0`. If it is not 0, do not ship that mode — the
   benchmark found an answer it could not cite.

---

## Phase 4 — legal and trust (blocking for real customer data)

1. **[you] [paid]** Form the legal entity (or use your existing company) and
   open a business bank account for Stripe payouts.
2. **[you] [paid]** Get counsel to review the drafts in `docs/legal/`:
   Terms of Service, Privacy Policy, DPA. Fill in the blanks (entity name,
   address, governing law, liability caps, sub-processors: Stripe, Google, your
   hosting provider).
3. **[you]** Publish those pages and link them from the landing page footer.
   Until then, do not accept real customer questionnaires — only synthetic or
   your own data.
4. **[you]** Keep `docs/SECURITY.md`'s checklist next to you and answer each
   item for your deployment; it is written for exactly this moment.
5. **[you] [paid]** Contract an independent penetration test. Put the report in
   `docs/` when it lands. Never claim it before it exists.

---

## Phase 5 — running it for real (hosting, backups, monitoring)

1. **[you] [paid]** Move off the free tunnel: a small VPS or Render (both config
   files are already in the repo: `render.yaml`, `render.production.yaml`).
   Set `EP_DATA` to a persistent disk, and all Phase 1–3 variables on the host.
2. **[you]** HTTPS only, behind a real domain; set `EP_PUBLIC_URL` to it.
3. **[you] [paid]** Off-host backups: a nightly copy of `EP_DATA` to object
   storage (rclone to Backblaze B2 / S3 / Google Drive). Then do a **restore
   drill**: restore into a scratch folder, start the app on it, sign in, export
   one run. Record the date in `docs/`.
4. **[you]** Monitoring: point a free uptime monitor (UptimeRobot, Better Stack)
   at `/api/health`; it returns 503 when data is not writable or a backup is
   stale, so the alert is real.
5. **[you]** Turn on the audit log's own check: `/api/audit` reports integrity;
   wire it to the same monitor if you want a tamper alert.

---

## Phase 6 — get the first real customer (this is the startup part)

1. **[you]** Pick 10 security/compliance people you can actually reach.
2. **[you]** Offer: "send me your worst security questionnaire, I will return
   it filled with a citation for every answer within a day, free." Do it by hand
   with the console first — that is your benchmark.
3. **[you]** Track time-to-first-approved-answer for each one (this is the M7
   measurement that the code cannot do for you): start when the file arrives,
   stop when you tap Finalize.
4. **[you]** After five, set the Trial length and the Team limits to what the
   data says (`server/billing.py`, `EP_TRIAL_DAYS`). Do not guess.
5. **[you]** Only then turn on paid signups and let Stripe charge.

---

## What is still missing in code (honest list)

- **M7** measured onboarding flow and the friction list — needs real usage data.
- **M8** real permissioned questionnaires with a human answer key — needs
  customers, not code.
- **Docker** end-to-end check (`TASKS.md` 8.1) — impossible on Termux; run it
  on the VPS in Phase 5 if you want that box ticked.
- Category assignment, due dates and email/Slack reminders exist as API calls
  only; the console has no controls for them yet.

## Definition of "launched"

- [ ] a stranger can pay with a real card and gets the plan they paid for;
- [ ] the webhook, not the browser, is what changes the plan;
- [ ] a real questionnaire with real policies produces an export every answer of
      which a named human approved;
- [ ] the public trust page contains only answers an admin explicitly published;
- [ ] backups restore into a working app, and `/api/health` is watched;
- [x] Terms and Privacy are published and linked (`/terms`, `/privacy`).
- [ ] DPA (deferred - add when first enterprise customer asks).
