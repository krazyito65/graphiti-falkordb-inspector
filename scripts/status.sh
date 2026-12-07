#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

echo "=== systemd services ==="
for svc in falkordb.service graphiti-mcp.service graphiti-inspector.service; do
  printf "  %-28s %s\n" "$svc" "$(systemctl --user is-active "$svc" 2>/dev/null || echo inactive)"
done

echo "=== endpoints ==="
printf "  Graphiti MCP (:8000) : "
curl -fsS http://127.0.0.1:8000/health 2>/dev/null || echo "unreachable"
echo ""
printf "  Inspector UI (:3000) : "
curl -fsS http://127.0.0.1:3000/health 2>/dev/null || echo "unreachable"
echo ""
printf "  FalkorDB     (:6379) : "
PY="${REPO_DIR}/.venv/bin/python"
if [[ ! -x "$PY" ]]; then PY="$(command -v python3)"; fi
"$PY" -c "import socket; s=socket.socket(); s.settimeout(1); s.connect(('127.0.0.1', 6379)); s.close(); print('listening')" 2>/dev/null || echo "unreachable"
