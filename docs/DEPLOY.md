# Deploying Evidence Platform

This guide is for a non-expert operator. It assumes you can run shell commands and edit
environment variables. It does not require a managed database: all state lives in one
directory.

## 1. Prerequisites

- A host with Docker (for the container path) or Python 3.12.
- A strong admin token:

```bash
export EP_ADMIN_TOKEN="$(openssl rand -base64 32)"
```

- A persistent directory for data. In Docker this is the `evidence_data` volume.

## 2. Fastest path: Docker Compose

```bash
cp .env.example .env
# Edit .env: set EP_ADMIN_TOKEN and EP_BASE_URL.
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:${EP_PORT:-8080}/api/health
```

Data is stored in the named volume `evidence_data` and survives `docker compose down`.
To stop:

```bash
docker compose down
```

To update:

```bash
git pull
docker compose build
docker compose up -d
```

## 3. Render

Use `render.yaml` (demo) or `render.production.yaml` (persistent disk). In the Render
dashboard, create a Blueprint from this repository and set the `sync: false` variables
there. Do not put secrets in the YAML file. The service listens on `PORT` and exposes
`/api/health`.

## 4. Fly.io

```bash
fly launch --no-deploy
fly volumes create evidence_data --size 10
fly secrets set EP_ADMIN_TOKEN="$EP_ADMIN_TOKEN" EP_BASE_URL="https://YOUR_APP.fly.dev"
fly deploy
fly status
curl -fsS https://YOUR_APP.fly.dev/api/health
```

Mount the volume at `/data` and keep `EP_DATA=/data/server`, `EVIDENCE_HOME=/data/engine`,
and `EP_MEMORY_DIR=/data/memory`.

## 5. Plain VPS

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt 2>/dev/null || true
EP_ADMIN_TOKEN="$EP_ADMIN_TOKEN" EP_DATA=/srv/ep/data EVIDENCE_HOME=/srv/ep/engine \
  python3 -m server.app --host 0.0.0.0 --port 8080
```

For a persistent service, run it under systemd or a process manager and put a reverse
proxy (Caddy, nginx) in front of it. Set `EP_TRUST_PROXY=1` when behind a proxy and
forward `X-Forwarded-Proto`.

## 6. First workspace

```bash
curl -sS -X POST https://YOUR_HOST/api/workspaces \
  -H "X-Admin-Token: $EP_ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"name":"acme","admin_user":"owner","admin_name":"Ada Lovelace"}'
```

Store the returned one-time password securely; it cannot be retrieved later.

## 7. Backups and restore

Automatic snapshots are written to `EP_DATA/backups`. On demand:

```bash
python3 -m server.backup backup --keep 14
python3 -m server.backup list
python3 -m server.backup check BACKUP.tar.gz
python3 -m server.backup drill BACKUP.tar.gz
```

Restore (stop the service first):

```bash
python3 -m server.backup restore BACKUP.tar.gz --force
```

For off-host copies, set `EP_BACKUP_OFFHOST_DIR` and run `offhost-drill`.

## 8. Health check

`GET /api/health` returns `200` when the data and engine directories are writable and
user stores are readable. It requires no authentication and returns no customer data.
Use it for Docker, Render, Fly.io, or your process manager.