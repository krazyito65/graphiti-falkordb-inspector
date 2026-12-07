#!/usr/bin/env bash
set -euo pipefail

systemctl --user stop graphiti-inspector.service graphiti-mcp.service falkordb.service
echo "Graphiti stack stopped."
