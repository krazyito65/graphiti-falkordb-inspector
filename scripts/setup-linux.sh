#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

SKIP_OLLAMA=0
NO_SYSTEMD=0
UPDATE_GRAPHITI=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-ollama) SKIP_OLLAMA=1 ;;
    --no-systemd) NO_SYSTEMD=1 ;;
    --update-graphiti) UPDATE_GRAPHITI=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: ./scripts/setup-linux.sh [OPTIONS]

Sets up the all-in-one local Graphiti MCP + FalkorDB + Visual Graph Inspector stack using uv.

Options:
  --skip-ollama       Skip pulling Ollama models and creating graphiti-llm / graphiti-embed
  --no-systemd        Skip rendering and enabling systemd --user services
  --update-graphiti   Pull latest upstream commits if vendor/graphiti already exists
  -h, --help          Show this help message
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
  shift
done

for cmd in uv git curl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: required command '$cmd' is not on PATH." >&2
    exit 1
  fi
done

UV_BIN="$(command -v uv)"
chmod +x "$REPO_DIR"/scripts/*.sh

echo "[1/5] Syncing root workspace with uv (FalkorDB + Inspector)..."
(cd "$REPO_DIR" && "$UV_BIN" sync)

echo "[2/5] Preparing config/.env..."
if [[ ! -f "$REPO_DIR/config/.env" ]]; then
  cp "$REPO_DIR/config/.env.example" "$REPO_DIR/config/.env"
  echo "  Created config/.env from config/.env.example."
else
  echo "  Keeping existing config/.env."
fi

echo "[3/5] Setting up upstream Graphiti MCP server in vendor/graphiti..."
GRAPHITI_DIR="$REPO_DIR/vendor/graphiti"
if [[ ! -d "$GRAPHITI_DIR/.git" ]]; then
  mkdir -p "$REPO_DIR/vendor"
  git clone --depth 1 https://github.com/getzep/graphiti.git "$GRAPHITI_DIR"
elif [[ "$UPDATE_GRAPHITI" -eq 1 ]]; then
  git -C "$GRAPHITI_DIR" pull --ff-only
fi
(cd "$GRAPHITI_DIR/mcp_server" && "$UV_BIN" sync)

if [[ "$SKIP_OLLAMA" -eq 0 ]]; then
  echo "[4/5] Pulling and building local Ollama models..."
  if ! command -v ollama >/dev/null 2>&1; then
    echo "Error: 'ollama' not found. Install Ollama or rerun with --skip-ollama if using a remote OpenAI-compatible API." >&2
    exit 1
  fi
  if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    echo "Error: Ollama daemon is not responding on http://127.0.0.1:11434. Start Ollama first or rerun with --skip-ollama." >&2
    exit 1
  fi
  ollama pull qwen2.5:7b
  ollama pull qwen3-embedding:0.6b
  ollama create graphiti-llm -f "$REPO_DIR/ollama/Modelfile.llm"
  ollama create graphiti-embed -f "$REPO_DIR/ollama/Modelfile.embed"
else
  echo "[4/5] Skipping Ollama setup (--skip-ollama)."
fi

if [[ "$NO_SYSTEMD" -eq 0 ]]; then
  echo "[5/5] Installing and starting systemd --user services..."
  if ! systemctl --user show-environment >/dev/null 2>&1; then
    echo "Error: systemd user session unavailable. In WSL2 enable systemd in /etc/wsl.conf, or rerun with --no-systemd." >&2
    exit 1
  fi
  UNIT_DIR="$HOME/.config/systemd/user"
  mkdir -p "$UNIT_DIR"

  for tpl in falkordb.service.template graphiti-mcp.service.template graphiti-inspector.service.template; do
    out="${tpl%.template}"
    sed -e "s|__REPO_DIR__|$REPO_DIR|g" -e "s|__UV_BIN__|$UV_BIN|g" \
      "$REPO_DIR/systemd/$tpl" > "$UNIT_DIR/$out"
  done

  systemctl --user daemon-reload
  systemctl --user enable --now falkordb.service graphiti-mcp.service graphiti-inspector.service

  for i in $(seq 1 30); do
    if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && \
       curl -fsS http://127.0.0.1:3000/health >/dev/null 2>&1; then
      echo "Setup complete:"
      echo "  Graphiti MCP : http://127.0.0.1:8000/mcp"
      echo "  Inspector UI : http://127.0.0.1:3000"
      echo "  FalkorDB     : redis://127.0.0.1:6379"
      exit 0
    fi
    sleep 1
  done
  echo "Warning: services enabled, but health endpoints did not respond within 30s. Check: systemctl --user status graphiti-mcp.service" >&2
  exit 1
else
  echo "[5/5] Skipping systemd setup (--no-systemd)."
fi
