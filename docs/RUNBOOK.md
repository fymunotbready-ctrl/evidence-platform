# Runbook

Operational steps for the person running this deployment. Every command assumes the
repo root and the environment variables the service already uses.

## 1. Start and deploy

```bash
EP_ADMIN_TOKEN="$(openssl rand -base64 32)" \
EP_DATA=/srv/ep/data EVIDENCE_HOME=/srv/ep/engine \
python3 -m server.app --port 8080 --host 0.0.0.0
```

- The process prints one line and then serves. It needs a writable `EP_DATA` and
  `EVIDENCE_HOME`; `--no-backup` turns off the daily snapshot thread.
- Container: `docker build -t evidence-platform .` then run with a volume at `/data`
  and the env vars from the `Dockerfile`. CI builds the image and hits `/api/health`
  before it is considered good.
- Behind a proxy: `EP_TRUST_PROXY=1`, `EP_PROXY_HOPS=<n>` (default 2, the client is the
  nth entry from the right), and forward `X-Forwarded-Proto`.
- Rollback: deploy the previous image/tag and keep the data directory unchanged. Code
  and data layout are backward compatible within v0.x; take a snapshot first anyway.

## 2. Create the first workspace

```bash
curl -sS -X POST https://YOUR_HOST/api/workspaces \
  -H "X-Admin-Token: $EP_ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"acme","admin_user":"owner","admin_name":"Ada Lovelace"}'
```

The response contains `admin_user`, a one-time `password` and a short-lived `token`.
Give the password to the owner over a channel you trust; it is never retrievable again.
They sign in at `/` with the workspace name, their username and that password, then add
reviewers and viewers under **Team**.

## 3. Backups

Automatic: the server writes a snapshot to `EP_DATA/backups` at start-up and every
`EP_BACKUP_INTERVAL` seconds (default 86400), keeping `EP_BACKUP_KEEP` (default 7).

```bash
python3 -m server.backup backup --keep 14       # on demand
python3 -m server.backup list                   # what exists
python3 -m server.backup check PATH.tar.gz      # validate, writes nothing
python3 -m server.backup drill PATH.tar.gz      # non-destructive restore drill
python3 -m server.backup restore PATH.tar.gz    # stop the server first; --force to replace
```

Set `EP_BACKUP_OFFHOST_DIR` to a directory on another host or mount to make every
maintenance pass copy the newest snapshot there and drill the copy:

```bash
EP_BACKUP_OFFHOST_DIR=/mnt/backup-host/evidence python3 -m server.backup offhost-drill PATH.tar.gz
```

The destination must be outside `EP_DATA`; the copy and its checksum sidecar are
written mode 0600. `EP_BACKUP_OFFHOST_KEEP` controls remote retention (defaults to
`EP_BACKUP_KEEP`).

A restore also brings back the sessions that were live when the snapshot was taken.
If the restore follows a suspected compromise, reset the affected passwords afterwards
(which revokes those sessions).

Snapshots protect against mistakes and corruption; the off-host copy is what protects
against losing the machine. A failed off-host drill is logged as a maintenance failure.

**Restore drill (do this once before onboarding anyone):** run `backup check` on the newest
archive, stop the service, copy `EP_DATA` aside, restore the archive into an empty
directory, start the service with `EP_DATA` pointing at it, sign in, open a run and
download its export, then delete the drill copy.

## 4. Retention

`EP_RETENTION_DAYS` deletes run folders older than N days on each maintenance pass;
`0` (default) keeps everything. Preview first:

```bash
python3 -m server.backup prune --days 90 --dry-run
```

Deleting a workspace from the console removes its documents, runs, users, sessions and
queue immediately; snapshots age out with the backup schedule.

## 5. Watching the service

- `GET /api/health` — 200 with `checks.data_writable`, `checks.engine_writable`,
  `checks.users_readable`; 503 when something is wrong. No auth required; no data returned.
- `GET /api/metrics` — admin only: request count, errors, runs, answers, logins,
  failed logins, uptime, members.
- `EP_DATA/access.log` — one line per request: time, IP, method, path, status, workspace,
  user, duration, request id, bytes. Rotated at 10 MB. Query strings and tokens are
  never written.
- `X-Request-Id` on every response matches the log line.
- `GET /api/audit` (admin, or **Download audit log** in the console) returns the last
  1,000 audit entries plus `integrity` for the whole hash chain — the artifact to hand a
  customer who asks who approved what.

```bash
# today's 5xx, by request id
awk '$5 ~ /^5/ {print}' /srv/ep/data/access.log | tail -50
```

## 6. Incident response

**Severity:** S1 = data exposed across workspaces, host compromise, or exports sent
with wrong answers; S2 = one workspace unavailable or a failed AI check degrading
answers; S3 = cosmetic or single-user issue.

1. **Contain** — stop the service (`Ctrl-C` or `kill <pid>`), or block the offending IP
   at the proxy. Do not delete logs.
2. **Preserve** — copy `EP_DATA`, `EVIDENCE_HOME` and `access.log` aside before any fix.
3. **Assess** — from the access log, list which workspaces and users were touched, and
   which runs were exported (`finalize` entries in `<workspace>/audit.jsonl`).
4. **Rotate** — new `EP_ADMIN_TOKEN`; for affected workspaces, reset user passwords
   under **Team** (which also revokes their sessions) and delete doubtfully approved
   answers rather than editing around them.
5. **Notify** — tell affected customers without undue delay and within 72 hours at the
   latest, with what happened, what data, and what you did. Do not speculate about
   cause in the first message.
6. **Fix and record** — ship the fix, then write a short post-incident note: timeline,
   impact, root cause, what changed. Add a regression test.

Kill the server by PID (`ss -ltnp` or `ps -o pid,cmd -C python3`), never by pattern
(`pkill -f server.app` can match your own shell).

## 7. Routine checks (weekly)

- `/api/health` returns 200 and a snapshot exists from the last 24 hours.
- `python3 -m server.backup list` shows `EP_BACKUP_KEEP` snapshots, and
  `python3 -m server.backup check` accepts the newest one.
- No unexpected `403`/`429` spike in `access.log`.
- `bash run_tests.sh` and `python3 -m bench.run_bench` still green; compare
  `bench/REPORT.md` to the previous run.
- Disk space: data + backups; a full disk breaks runs and snapshots.

## 8. Support

Support email: [SUPPORT EMAIL]. Status page: [URL, or "none yet — email us"]. There is
no on-call rotation in this runbook; say so to customers instead of implying 24/7.
