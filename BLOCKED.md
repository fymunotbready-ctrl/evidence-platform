# BLOCKED

## 1.5 Health check works inside Docker; test with a container smoke script

Blocked because the Docker CLI and daemon are not available in this environment, so the
container smoke script could not be executed here. The health endpoint itself was
verified locally (`GET /api/health` returned `ok: true`), and `scripts/container_smoke.sh`
was added and passed `bash -n`. Run it on a Docker-capable host before claiming the
Docker health check is proven.
## 7.2 Optional at-rest encryption for uploaded policy files

Blocked (intentionally not implemented): XOR/stream-style obfuscation is not real
security. Rather than ship misleading crypto, at-rest encryption is left to the
host disk/volume layer. Documented in docs/SECURITY.md and docs/SECURITY_REVIEW_PACKAGE.md.
If application-level encryption is later required, use a vetted library (e.g. cryptography)
and add it as an explicit dependency.

## 8.1 Fresh clone, Docker up, entire first-run flow end to end

Blocked because Docker is unavailable in this environment. Run on a Docker-capable
host: clone, `docker compose up`, walk signup -> upload policies -> upload
questionnaire -> run -> review -> finalize -> export, and record results in
FINAL_REPORT.md.
