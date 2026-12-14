#!/bin/sh
# Cursor launches this as the sport-app MCP server (stdio).
set -eu
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
exec "$ROOT/backend/.venv/bin/python" -m app.mcp.server
