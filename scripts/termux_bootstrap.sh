#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. Install Termux packages ==="
pkg update -y
pkg install -y python git curl

echo "=== 2. Get the code ==="
if [ ! -d "$HOME/evidence-platform" ]; then
  git clone https://github.com/fymunotbready-ctrl/evidence-platform.git "$HOME/evidence-platform"
fi
cd "$HOME/evidence-platform"

echo "=== 3. Run tests ==="
python3 -m unittest discover -s tests
echo "TESTS OK"

echo "=== 4. Start app (background) ==="
export EP_DATA="$HOME/evidence-data"
mkdir -p "$EP_DATA"
nohup python3 -m server.app > "$HOME/evidence.log" 2>&1 &
APP_PID=$!
echo "App PID: $APP_PID"
sleep 3
curl -fsS http://127.0.0.1:8080/api/health && echo " -> HEALTH OK" || { echo "FAILED"; tail -30 "$HOME/evidence.log"; exit 1; }

echo "=== 5. Optional: expose publicly via cloudflared tunnel ==="
if command -v cloudflared >/dev/null 2>&1; then
  nohup cloudflared tunnel --url http://127.0.0.1:8080 > "$HOME/tunnel.log" 2>&1 &
  sleep 4
  grep -o "https://[a-z0-9-]*\.trycloudflare.com" "$HOME/tunnel.log" | head -1
else
  echo "cloudflared not installed. To install: pkg install cloudflared"
  echo "Then run: cloudflared tunnel --url http://127.0.0.1:8080"
fi

echo "=== Done. App running on http://127.0.0.1:8080 ==="
echo "Logs: $HOME/evidence.log"
echo "Stop: kill $APP_PID"
