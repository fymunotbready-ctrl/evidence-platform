# Launch blocker checklist (human-only)

Use this before pointing real customer data at a deployment. Code-complete
items are listed in `STATUS.md`; this file tracks only the things that require a
human, an account, money or a third party.

## 1. Google Drive connector (M3)
- [ ] Create a Google Cloud project and OAuth 2.0 Web client.
- [ ] Configure the consent screen (app name, support email, scopes:
      `drive.file` or the read-only scopes the connector uses).
- [ ] Set `EP_GOOGLE_CLIENT_ID` and `EP_GOOGLE_CLIENT_SECRET` in the host.
- [ ] Set `EP_GOOGLE_REDIRECT_URI` to the production `/app` URL.
- [ ] Run the end-to-end Drive test against a real account:
      connect -> import policy -> import questionnaire into preview -> correct ->
      run -> finalize -> push; confirm the uploaded file is
      `<source name> — answers.xlsx`.
- [ ] Verify revoke and token refresh on expiry.

## 2. Billing (Stripe)
- [ ] Create Team and Business products + recurring monthly prices (test mode).
- [ ] Activate the Customer Portal (cancel, plan change, payment method).
- [ ] Create the webhook endpoint at `POST /api/stripe/webhook` for
      `checkout.session.completed`, `customer.subscription.created`,
      `customer.subscription.updated`, `customer.subscription.deleted`.
- [ ] Enroll MFA for at least one admin (checkout requires it).
- [ ] Set `EP_STRIPE_SECRET_KEY`, `EP_STRIPE_PRICE_TEAM`,
      `EP_STRIPE_PRICE_BUSINESS`, `EP_STRIPE_WEBHOOK_SECRET`,
      `EP_PUBLIC_URL`.
- [ ] End-to-end test with `4242 4242 4242 4242`, then `stripe trigger`.
- [ ] Verify cancel/unpaid/expired falls back to Trial limits and resubscribe
      restores the paid plan.
- [ ] Repeat in live mode with live keys and a separate live webhook endpoint.

## 3. LLM provider
- [ ] Choose provider mode (`off` is the default; `local` or `hosted`).
- [ ] Set `EP_LLM_PROVIDER`, `EP_LLM_URL` (loopback only unless hosted),
      `EP_LLM_API_KEY` (or host secret) and `EP_LLM_LOCAL_ONLY=1` for on-prem.
- [ ] Run `python3 -m bench.run_bench --agent --agent-llm <mode>` and review
      `bench/REPORT.md`; confirm UNSAFE=0.
- [ ] Run at least one real customer questionnaire through the agent path and
      compare auto-coverage to the synthetic benchmark.

## 4. Legal
- [ ] Fill entity name, address, jurisdiction, support and security contacts in
      `docs/legal/TERMS.md`, `PRIVACY.md`, `DPA.md`, `SUBPROCESSORS.md`.
- [ ] Counsel review of all four legal drafts.
- [ ] Publish (do not ship drafts as final terms).

## 5. Backups and operations
- [ ] Set `EP_BACKUP_OFFHOST_DIR` to a separate host or mount.
- [ ] Run `python3 -m server.backup backup`, copy off-host, `restore --force`
      into an empty target, and verify the round trip.
- [ ] Schedule the daily snapshot (cron/systemd) and retention pruning.
- [ ] Configure monitoring/alerting and an error-tracking sink.
- [ ] Document on-call and incident response in `docs/RUNBOOK.md`.

## 6. Security assurance
- [ ] Independent penetration test against a staging deployment.
- [ ] Confirm at-rest encryption decision (disk-level or application-level)
      and document it.
- [ ] Review `docs/SECURITY.md` hardening checklist item by item.

## 7. Product completeness (M5-M8)
- [ ] M5: category assignment, email/Slack notifications, due dates.
- [x] M6: explicit admin-only publish/unpublish controls for the trust page
      (confirm step, approved-answer gate, audit); see `TASKS.md` 6.3/6.4.
- [ ] M7: measure time-to-first-approved-answer and fix onboarding friction.
- [ ] M8: collect permissioned real questionnaires with a human answer key and
      rerun the benchmark.

## 8. Data and accuracy
- [ ] Keep synthetic or non-sensitive data only until a DPA is signed and a
      restore drill has passed.
- [ ] Re-run `python3 -m unittest discover -s tests` and `bash run_tests.sh`
      on the release commit.

## Sign-off
- [ ] Owner: ____________________  Date: __________
- [ ] Security review: __________  Date: __________
- [ ] Legal review: _____________  Date: __________
EOF
