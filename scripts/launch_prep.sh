#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. Verify tooling ==="
command -v python3 >/dev/null || { echo "python3 missing"; exit 1; }
command -v docker >/dev/null || { echo "docker missing - install Docker Desktop / engine first"; exit 1; }
docker info >/dev/null 2>&1 || { echo "docker daemon not running - start Docker first"; exit 1; }
echo "python3: $(python3 --version)"
echo "docker: $(docker --version)"

echo "=== 2. Run full test suite ==="
python3 -m unittest discover -s tests
echo "TESTS OK"

echo "=== 3. Build and start container ==="
docker compose up -d --build

echo "=== 4. Wait for health ==="
for i in $(seq 1 30); do
  if curl -fsS http://localhost:8080/api/health >/tmp/health.json 2>/dev/null; then
    echo "HEALTH: $(cat /tmp/health.json)"
    break
  fi
  sleep 2
done
curl -fsS http://localhost:8080/api/health >/dev/null || { echo "HEALTH FAILED"; docker compose logs --tail=50; exit 1; }

echo "=== 5. Smoke: signup + health already verified ==="
echo "Container is up at http://localhost:8080"

echo "=== 6. Manual end-to-end checklist (do these in the browser) ==="
cat <<'CHECKLIST'
  [ ] Open http://localhost:8080
  [ ] Sign up a workspace (owner password >= 10 chars)
  [ ] Upload 2-3 policy docs (data/policies)
  [ ] Upload sample questionnaire (CSV/XLSX/DOCX)
  [ ] Run -> review flagged answers -> approve/edit
  [ ] Finalize and export final.xlsx; open it
  [ ] Download answers (xlsx or docx depending on input)
  [ ] Check /value/<workspace> value report
  [ ] Check /trust/<workspace> trust center
  [ ] Sign out, sign back in (MFA if enabled)
  [ ] Record results in FINAL_REPORT.md
CHECKLIST

echo "=== 7. Launch (production) checklist ==="
cat <<'LAUNCH'
  [ ] Set EP_BASE_URL=https://yourdomain in .env
  [ ] Put an HTTPS reverse proxy (Caddy/nginx) in front of :8080
  [ ] Mount a persistent volume for /data
  [ ] Create Google OAuth app -> set EP_GOOGLE_CLIENT_ID/SECRET (human-only)
  [ ] Stripe live keys + webhook (human-only)
  [ ] LLM API key (optional) -> OPENAI_API_KEY
  [ ] Run 5 real questionnaires, record misses (NEEDS_HUMAN.md)
  [ ] Legal/DPA/counsel review (human-only)
  [ ] Independent pen test (human-only)
  [ ] Off-host backups (human-only)
  [ ] docker compose up -d --build  (on the host)
LAUNCH

echo "=== Done. Container running. Stop with: docker compose down ==="
