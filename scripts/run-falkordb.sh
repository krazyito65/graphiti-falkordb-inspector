#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PY="$REPO_DIR/.venv/bin/python"

if [[ ! -x "$PY" ]]; then
  echo "Error: $PY not found. Run ./scripts/setup-linux.sh or 'uv sync' first." >&2
  exit 1
fi

HOST="${FALKORDB_HOST:-127.0.0.1}"
PORT="${FALKORDB_PORT:-6379}"
DATA_DIR="${FALKORDB_DATA_DIR:-$REPO_DIR/data}"
mkdir -p "$DATA_DIR"

mapfile -t PATHS < <("$PY" -c "import redislite; print(redislite.__redis_executable__); print(redislite.__falkordb_module__)")
REDIS_SERVER="${PATHS[0]}"
FALKORDB_SO="${PATHS[1]}"

ARGS=(
  --loadmodule "$FALKORDB_SO"
  --bind "$HOST"
  --port "$PORT"
  --protected-mode yes
  --dir "$DATA_DIR"
  --dbfilename dump.rdb
  --save 60 1
  --appendonly yes
)

if [[ -n "${FALKORDB_PASSWORD:-}" ]]; then
  ARGS+=(--requirepass "$FALKORDB_PASSWORD")
fi

exec "$REDIS_SERVER" "${ARGS[@]}"
