#!/bin/sh
# Local Streamable HTTP MCP for DeepSeek Harness. Stdio stays in guided-workout-mcp.sh.
set -eu
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.cursor/mcp.env"
if [ -f "$ENV_FILE" ]; then
  saved_url=${SPORT_APP_API_URL-}
  saved_token=${SPORT_APP_MCP_TOKEN-}
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
  if [ -n "$saved_url" ]; then
    export SPORT_APP_API_URL=$saved_url
  fi
  if [ -n "$saved_token" ]; then
    export SPORT_APP_MCP_TOKEN=$saved_token
  fi
fi
cd "$ROOT/backend"
exec "$ROOT/backend/.venv/bin/python" -m app.mcp.server --http
