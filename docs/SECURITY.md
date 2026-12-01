# Security

What is in place, what is not, and how to report a problem. Written to be checked
against the code, not to sound reassuring.

## Reporting a vulnerability

Email [SECURITY CONTACT] with the affected version, a description and reproduction
steps. Please do not test against a deployment you do not own. We aim to acknowledge
within [2] business days and to tell you what we fixed and when. There is no bug
bounty and no paid disclosure programme.

## Trust boundary

```
browser ──TLS──> reverse proxy ──> server.app (one process, stdlib)
                                     ├── EP_DATA/tenants/<ws>/   documents, runs, users
                                     ├── EP_DATA/sessions.json   hashed sessions
                                     ├── EVIDENCE_HOME/<ws>/     review queue, audit, memory
                                     └── EP_DATA/backups/        daily snapshots
                                              │
                                              └── optional: model provider (hosted AI check)
```

The server holds all customer data in local files. There is no separate database and
no internal network hop, so the filesystem and the host account are the security
boundary. Anyone with root on the host can read every workspace.

## Assets

1. Uploaded policy documents and questionnaires (customer confidential).
2. Draft and approved answers (customer confidential, exported to their customers).
3. The audit log (who approved what).
4. User credentials and sessions.
5. The admin token that can create workspaces.

## Threats and what stops them

| Threat | Control | Residual risk |
|---|---|---|
| Reading another workspace's data | Every query is built from the session workspace; file paths are `tenant_dir(session_ws, ...)`; cross-workspace run IDs return 404 (tested) | A filesystem or host compromise defeats this |
| Guessing a password | scrypt (n=2^14) hashes, identical error and cost for unknown user and wrong password, sign-in capped per account (`EP_RATE_LOGIN_ACCOUNT`, 10 per 15 min) and per IP (`EP_RATE_LOGIN`, 30 per 15 min); TOTP MFA when enrolled; password-reset requests capped per IP (`EP_RATE_PASSWORD_RESET`, 5 per 15 min) and per account (`EP_RATE_PASSWORD_RESET_ACCOUNT`, 3 per 15 min), confirmations per IP (`EP_RATE_PASSWORD_RESET_CONFIRM`, 10 per 15 min); reset tokens are single-use, hashed, 1-hour expiry, and one live token per account | Without MFA, an attacker with many addresses still gets only 10 tries at one account per 15 minutes, but nothing stops slow, low-volume guessing forever |
| Stale privilege after a demotion | Sessions re-read the account on every request, so a role change, rename or disable applies to open sessions immediately (tested) | An issued session cannot be selectively scoped down; it is re-evaluated, not cached |
| Stolen session token | Random 32-byte tokens, stored as SHA-256 digests, HttpOnly + SameSite=Strict cookie, 12-hour expiry, revoked on logout, password change or reset, disable and workspace delete | A token in a proxy log or a compromised browser |
| Cross-site request forgery | SameSite=Strict cookies, plus a required `X-EP-Client: console` header on cookie-authenticated writes — a plain form cannot set it, and a cross-origin fetch would need a CORS preflight this server never approves | A same-site XSS would bypass it; there is no XSS sink found (no innerHTML, strict CSP) |
| Impersonating a reviewer in the audit log | The reviewer is the signed-in user; a `reviewer` field in the request body is ignored (tested) | An admin can create a user with someone else's display name; audit entries also carry a stable user id |
| Malicious upload | Extension allow-list, 20 MB request cap, 20 MB unpacked cap for docx/xlsx, no macro or script execution, PDF parsed as text only | A parser bug in `zipfile`/our PDF reader; run the service as a non-root user |
| Prompt injection inside a document | Documents are untrusted; injected instructions never auto-answer, and the AI check is a yes/no gate, not an instruction follower | A crafted document could still mislead retrieval; human review remains mandatory |
| Approval of a no-evidence answer being learned | Not-found approvals are never written to memory (tested) | Other approved answers are learned; edit them instead of approving a wrong draft |
| Silent AI-check failure | `verify.status` per run, per-answer `verification` in the export, failures clamped to human review | A model that confidently says "yes" to a wrong answer is not caught |
| Tampering with the audit log | Each entry hashes the previous one; `AuditLog.verify()` detects edits | Deleting the whole file is not detectable without an external copy |
| Data loss | Daily snapshot to `EP_DATA/backups` (7 kept), optional off-host copy and drill, retention sweep, documented restore, tested round trip | Off-host drilling requires `EP_BACKUP_OFFHOST_DIR` pointing at a separate host or mount |
| Cost or resource exhaustion | Per-IP and per-tenant rate limits; sign-in throttling; upload caps; per-run cleanup on failure | A determined tenant can still spend CPU; a slow model call is serialized per workspace, not globally, but there is no queue |

## Deliberately not claimed

- No SOC 2, ISO 27001 or HIPAA certification, and no audit opinion.
- No independent penetration test has been performed. The table above is a design
  review, not a test by a third party.
- No vulnerability scanning, WAF, IDS or runtime anomaly detection.
- TOTP MFA is implemented (enrollment, verification at sign-in, disable with
  password + code). MFA enforcement is required by default for privileged roles
  (`admin`, `reviewer`); set `EP_MFA_ENFORCEMENT=optional` to let them opt in.
  A privileged user who is not enrolled can still bootstrap through
  `/api/mfa/setup` and `/api/mfa/verify`; protected actions return a
  `mfa_required` error until enrollment completes. MFA recovery codes are stored
  hashed and are one-time use. SSO (trusted-header and OIDC code exchange) and SCIM v2
  provisioning are implemented. Password policy enforces length, character-class
  variety and a small common-password denylist.
- No at-rest encryption of the data directory beyond whatever the host disk provides.
- Backup snapshots carry a SHA-256 sidecar and support non-destructive restore drills.
  When `EP_BACKUP_OFFHOST_DIR` is set, each maintenance pass copies the newest archive
  there and drills the copy. There is still no formal backup encryption, and snapshots
  are mode 0600 on the host disk.
- No multi-region replication, no tested disaster recovery.
- No secrets manager: configuration arrives through environment variables.

## Hardening checklist for a real deployment

1. Run as a dedicated non-root user; `EP_DATA` and `EVIDENCE_HOME` owned by it, mode 0700.
2. Terminate TLS at a proxy you control; set `EP_TRUST_PROXY=1` and the right
   `EP_PROXY_HOPS`; confirm `X-Forwarded-Proto: https` reaches the app so cookies are
   `Secure` and HSTS is sent.
3. Use a 32+ character `EP_ADMIN_TOKEN`, kept in the host's secret store, not in git.
4. Set `EP_BACKUP_OFFHOST_DIR` to a separate host or mount so each snapshot is copied
   off-host and drilled automatically.
5. Keep `EP_LLM_PROVIDER=off` until a DPA covers the provider, or `local`/`EP_LLM_LOCAL_ONLY=1`.
6. Watch `/api/health` (503 means the data or engine directory is unwritable) and
   `/api/metrics` as an admin.
7. Rotate the admin token and reset user passwords after any suspected exposure.
