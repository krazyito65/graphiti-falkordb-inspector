#!/usr/bin/env bash
set -euo pipefail

systemctl --user start falkordb.service graphiti-mcp.service graphiti-inspector.service

for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && \
     curl -fsS http://127.0.0.1:3000/health >/dev/null 2>&1; then
    echo "Graphiti stack started:"
    echo "  Graphiti MCP : http://127.0.0.1:8000/mcp"
    echo "  Inspector UI : http://127.0.0.1:3000"
    echo "  FalkorDB     : redis://127.0.0.1:6379"
    exit 0
  fi
  sleep 1
done

echo "Error: health checks timed out. Check 'journalctl --user -u graphiti-mcp.service -n 50 --no-pager'." >&2
exit 1
