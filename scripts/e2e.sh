#!/usr/bin/env bash
# Run Playwright against a temporary API and web server.
# Set PLAYWRIGHT_BROWSERS_PATH if Chromium is installed outside /opt/pw-browsers.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_PORT="${POSTMORTEM_BACKEND_PORT:-8100}"
FRONTEND_PORT="${POSTMORTEM_FRONTEND_PORT:-3000}"

# Keep this check before the cleanup trap, which deletes the database of the other stack.
for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if curl -s -o /dev/null "http://localhost:$port"; then
    echo "Port $port is in use. Stop that server or set a different port." >&2
    exit 1
  fi
done

DB_FILE="$REPO_ROOT/backend/_e2e.db"
LOG_DIR="$(mktemp -d)"

cleanup() {
  set +e
  [[ -n "${BACKEND_PID:-}" ]] && kill "$BACKEND_PID" 2>/dev/null
  [[ -n "${FRONTEND_PID:-}" ]] && kill "$FRONTEND_PID" 2>/dev/null
  rm -f "$DB_FILE"
}
trap cleanup EXIT

rm -f "$DB_FILE"

(
  cd "$REPO_ROOT/backend"
  PYTHONPATH=. \
  POSTMORTEM_DEV_BYPASS=1 \
  POSTMORTEM_DATABASE_URL="sqlite:///./_e2e.db" \
  POSTMORTEM_LLM_API_KEY="" \
  POSTMORTEM_TRAJECTORY_DIR="tests/fixtures/trajectories" \
  POSTMORTEM_CORS_ORIGINS="http://localhost:$FRONTEND_PORT,http://127.0.0.1:$FRONTEND_PORT" \
  python3 -m uvicorn postmortem.app:create_app --factory \
    --host 127.0.0.1 --port "$BACKEND_PORT" --log-level warning \
    >"$LOG_DIR/backend.log" 2>&1
) &
BACKEND_PID=$!

(
  cd "$REPO_ROOT/frontend"
  # Server-only env for the BFF proxy; the browser talks same-origin to /bff. The
  # backend runs with dev-bypass, so an empty token is fine (proxy sends no auth).
  POSTMORTEM_API_ORIGIN="http://localhost:$BACKEND_PORT" \
  POSTMORTEM_API_TOKEN="" \
  POSTMORTEM_BFF_RATE_LIMIT=10000 \
  npx next dev -p "$FRONTEND_PORT" \
    >"$LOG_DIR/frontend.log" 2>&1
) &
FRONTEND_PID=$!

echo "Waiting for backend on :$BACKEND_PORT ..."
until curl -sf "http://127.0.0.1:$BACKEND_PORT/healthz" >/dev/null; do sleep 1; done
echo "Waiting for frontend on :$FRONTEND_PORT ..."
until curl -sf -o /dev/null "http://localhost:$FRONTEND_PORT/incidents"; do sleep 2; done

cd "$REPO_ROOT/frontend"
PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-/opt/pw-browsers}" \
UI_BASE="http://localhost:$FRONTEND_PORT" \
npx playwright test "$@"
