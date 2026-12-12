#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

SKIP_OLLAMA=0
INSTALL_OLLAMA=0
OLLAMA_KEEP_ALIVE_VAL="1m"
NO_SYSTEMD=0
UPDATE_GRAPHITI=0
GRAPHITI_REF="v1.0.0rc1"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-ollama) SKIP_OLLAMA=1 ;;
    --install-ollama) INSTALL_OLLAMA=1 ;;
    --ollama-keep-alive)
      if [[ $# -lt 2 ]]; then
        echo "Error: --ollama-keep-alive requires a duration argument (e.g., 1m, 5m, none)." >&2
        exit 1
      fi
      OLLAMA_KEEP_ALIVE_VAL="$2"
      shift
      ;;
    --ollama-keep-alive=*)
      OLLAMA_KEEP_ALIVE_VAL="${1#*=}"
      ;;
    --no-systemd) NO_SYSTEMD=1 ;;
    --graphiti-ref)
      if [[ $# -lt 2 ]]; then
        echo "Error: --graphiti-ref requires a tag or branch argument (e.g., v1.0.0rc1)." >&2
        exit 1
      fi
      GRAPHITI_REF="$2"
      shift
      ;;
    --graphiti-ref=*)
      GRAPHITI_REF="${1#*=}"
      ;;
    --update-graphiti) UPDATE_GRAPHITI=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: ./scripts/setup-linux.sh [OPTIONS]

Sets up the all-in-one local Graphiti MCP + FalkorDB + Visual Graph Inspector stack using uv.

Options:
  --install-ollama            Install Ollama via official installer (uses sudo), configure systemd
                              OLLAMA_KEEP_ALIVE drop-in, and start Ollama before pulling models
  --ollama-keep-alive <dur>   Ollama VRAM keep-alive duration for --install-ollama (default: 1m; 'none' skips)
  --skip-ollama               Skip Ollama setup/model pulls (for external OpenAI-compatible APIs)
  --no-systemd                Skip installing/enabling user systemd services
  --graphiti-ref <ref>        Upstream getzep/graphiti tag or branch to install (default: v1.0.0rc1)
  --update-graphiti           Fetch and check out --graphiti-ref if vendor/graphiti already exists
  -h, --help                  Show this help message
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

if [[ "$INSTALL_OLLAMA" -eq 1 && "$SKIP_OLLAMA" -eq 1 ]]; then
  echo "Error: --install-ollama and --skip-ollama cannot be used together." >&2
  exit 1
fi

if [[ ! "$OLLAMA_KEEP_ALIVE_VAL" =~ ^[0-9a-zA-Z.-]+$ ]]; then
  echo "Error: invalid --ollama-keep-alive value '$OLLAMA_KEEP_ALIVE_VAL'." >&2
  exit 1
fi

if [[ ! "$GRAPHITI_REF" =~ ^[0-9a-zA-Z._][0-9a-zA-Z._/-]*$ ]]; then
  echo "Error: invalid --graphiti-ref value '$GRAPHITI_REF'." >&2
  exit 1
fi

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

echo "[3/5] Setting up upstream Graphiti MCP server (${GRAPHITI_REF}) in vendor/graphiti..."
GRAPHITI_DIR="$REPO_DIR/vendor/graphiti"
if [[ ! -d "$GRAPHITI_DIR/.git" ]]; then
  mkdir -p "$REPO_DIR/vendor"
  git clone --depth 1 --branch "$GRAPHITI_REF" https://github.com/getzep/graphiti.git "$GRAPHITI_DIR"
elif [[ "$UPDATE_GRAPHITI" -eq 1 ]]; then
  git -C "$GRAPHITI_DIR" fetch --depth 1 origin "$GRAPHITI_REF"
  git -C "$GRAPHITI_DIR" checkout -f FETCH_HEAD
fi
(
  cd "$GRAPHITI_DIR/mcp_server"
  "$UV_BIN" sync
  "$UV_BIN" pip install --python .venv/bin/python -e "..[falkordb]"
)

if [[ "$SKIP_OLLAMA" -eq 0 ]]; then
  echo "[4/5] Configuring and pulling local Ollama models..."
  if ! command -v ollama >/dev/null 2>&1; then
    if [[ "$INSTALL_OLLAMA" -eq 1 ]]; then
      echo "  Installing Ollama via official installer (requires sudo)..."
      curl -fsSL https://ollama.com/install.sh | sh
    else
      echo "Error: 'ollama' not found. Rerun with --install-ollama (uses sudo) or --skip-ollama if using a remote OpenAI-compatible API." >&2
      exit 1
    fi
  fi

  if [[ "$INSTALL_OLLAMA" -eq 1 ]]; then
    if [[ "$NO_SYSTEMD" -eq 0 ]] && command -v systemctl >/dev/null 2>&1 && \
       systemctl list-unit-files ollama.service >/dev/null 2>&1; then
      if [[ "$OLLAMA_KEEP_ALIVE_VAL" != "none" ]]; then
        sudo mkdir -p /etc/systemd/system/ollama.service.d
        printf '[Service]\nEnvironment="OLLAMA_KEEP_ALIVE=%s"\n' "$OLLAMA_KEEP_ALIVE_VAL" | \
          sudo tee /etc/systemd/system/ollama.service.d/override.conf >/dev/null
      fi
      sudo systemctl daemon-reload
      sudo systemctl enable --now ollama.service
      sudo systemctl restart ollama.service
    elif ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
      echo "  Starting 'ollama serve' in background (logs: /tmp/ollama-serve.log)..."
      nohup ollama serve >/tmp/ollama-serve.log 2>&1 &
    fi

    for _ in $(seq 1 30); do
      if curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        break
      fi
      sleep 1
    done
  fi

  if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    echo "Error: Ollama daemon is not responding on http://127.0.0.1:11434. Start Ollama first, rerun with --install-ollama, or use --skip-ollama." >&2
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
