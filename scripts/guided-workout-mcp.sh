#!/bin/sh
# Cursor launches this as the sport-app MCP server (stdio).
set -eu
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.cursor/mcp.env"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi
cd "$ROOT/backend"
exec "$ROOT/backend/.venv/bin/python" -m app.mcp.server
