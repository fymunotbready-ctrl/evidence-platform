# Security review package

A starting point for an outside reviewer. Keep this document honest; it describes
the system as built, not as marketed.

## 1. Architecture overview
- Single Python HTTP server (`server/app.py`) + static UI (`server/ui.py`).
- Per-workspace data under `EP_DATA/tenants/<workspace>/`: policies, runs, users.
- Sessions stored hashed in `EP_DATA/sessions.json`; passwords scrypt-hashed.
- LLM calls (optional) go through a provider selected by env vars; extractive
  drafting is the default and needs no network.
- Optional Docker deployment (`Dockerfile`, `docker-compose.yml`); config via env vars.

## 2. Data flows
- Upload policy -> stored on disk under tenant/policies; hashed for change detection.
- Upload questionnaire -> parsed into questions; preview allows correction.
- Run -> retrieval over policy chunks -> draft answer + citation sentence ->
  critique -> route (auto vs needs review).
- Review -> human approve/reject/edit -> finalize -> export XLSX.
- Audit log -> append-only JSONL per tenant with integrity verification.
- Trust center -> public read-only answers (only if published; see 6.1).

## 3. Authentication & authorization
- Roles: admin (3), reviewer (2), viewer (1). `auth.at_least`.
- Sessions: random token, stored as SHA-256 digest, expiry, capped per user.
- MFA: TOTP (stdlib) for admin accounts, recovery codes. Enforcement via
  `EP_MFA_ENFORCEMENT` (required/optional). Concierge review links use an
  MFA-exempt reviewer account scoped to that workspace.
- CSRF protection on state-changing requests; secure-cookie flag when HTTPS.
- API keys (`epk_`) for programmatic access.

## 4. Threat model (draft)
- Assets: policy documents, questionnaires, answers, user credentials, audit log.
- Trust boundaries: browser <-> server; server <-> LLM provider; server <-> SMTP.
- Likely threats:
  - Prompt injection via policy text into LLM drafting (mitigated: citation must
    exist in source; routed to review otherwise; extractive default).
  - Cross-tenant data access (mitigated: workspace from session, path scoping).
  - Session theft (mitigated: hashed tokens, expiry, secure cookies on HTTPS).
  - File upload abuse (size/type checks; no execution of uploads).
  - At-rest exposure: policy files are stored plaintext; at-rest encryption is not implemented (7.2 open). Recommend disk/volume-level encryption.
- Residual risks: single-process server, no rate limiting beyond login; operator
  with filesystem access can read data unless at-rest encryption enabled.

## 5. Secrets & configuration
- All secrets via env vars; `.env.example` lists them. No secrets in repo.
- `EP_ADMIN_TOKEN` gates workspace creation and concierge.
- At-rest encryption not implemented; rely on disk/volume-level encryption for data at rest.

## 6. Verification commands
- `python3 -m unittest discover -s tests`
- `GET /api/health`
- `python3 -m server.app` (local)
- Audit: `GET /api/audit` returns integrity result.

## 7. Known limitations
- No horizontal scaling; single process.
- At-rest encryption not implemented; rely on disk/volume-level encryption.
- Docker health check not yet smoke-tested in this environment (see BLOCKED.md).