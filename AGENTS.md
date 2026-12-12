# AGENTS.md — Setup & Operations Guide

Instructions for coding agents and developers setting up this all-in-one local **Graphiti MCP + FalkorDB + Visual Graph Inspector** stack on **Linux or Windows WSL2** using `uv`.

---

## Architecture & Ports

| Component | Service / Binary | Bind / Endpoint | Notes |
| --- | --- | --- | --- |
| Database | `falkordb.service` (`scripts/run-falkordb.sh`) | `redis://127.0.0.1:6379` | Native FalkorDB via `falkordblite` (`redislite` + `falkordb.so`), RDB + AOF in `data/` |
| MCP Server | `graphiti-mcp.service` (`vendor/graphiti/mcp_server`) | `http://127.0.0.1:8000/mcp` | HTTP transport, reads `config/.env` + `config/config-local-ollama-falkordb.yaml` |
| Inspector | `graphiti-inspector.service` (`graph_inspector.py`) | `http://127.0.0.1:3000` | Read-only visual graph inspector UI (`/health`, `/api/graphs`, `/api/graph`) |
| LLM / Embed | Ollama (`ollama serve`) or remote gateway | `http://127.0.0.1:11434/v1` | OpenAI-compatible API; local defaults: `graphiti-llm` (`qwen2.5:7b`) + `graphiti-embed` (`qwen3-embedding:0.6b`) |

No Docker containers are required.

---

## Prerequisites (Linux / WSL2)

1. **Clone on native Linux storage**, not on `/mnt/c/`:
   - Putting `vendor/`, `.venv/`, or `data/` on `/mnt/c/` hurts `uv`/SQLite/Redis performance and can break file permissions and persistence. Use `$HOME` (for example `~/src/graphiti-falkordb-inspector`).
2. **Enable `systemd` in WSL2** (skip on native Linux):
   ```ini
   # /etc/wsl.conf
   [boot]
   systemd=true
   ```
   After creating or editing `/etc/wsl.conf`, run `wsl.exe --shutdown` from Windows PowerShell and reopen your WSL shell.
3. **Install required CLI tools inside Linux / WSL2:**
   - `git`, `curl`, and `uv`:
     ```bash
     curl -LsSf https://astral.sh/uv/install.sh | sh
     ```
   - `python`: managed automatically by `uv` (pinned to `3.15` in `.python-version`, supporting `>=3.12`).
4. **Model backend (choose one):**
   - **Local Ollama (default):** Install [Ollama](https://ollama.com) inside Linux/WSL2 and verify `ollama serve` responds on `http://127.0.0.1:11434/api/tags`.
   - **Remote / corporate OpenAI-compatible endpoint:** Skip local Ollama and configure `OPENAI_API_URL`, `OPENAI_API_KEY`, `MODEL_NAME`, and `EMBEDDER_MODEL` in `config/.env`.

---

## Step-by-Step Setup (Linux / WSL2)

### 1. Clone the repository
```bash
mkdir -p ~/src && cd ~/src
git clone https://github.com/krazyito65/graphiti-falkordb-inspector.git
cd graphiti-falkordb-inspector
```

### 2. Run automated setup

**Fresh machine (auto-install Ollama via `sudo` + configure `OLLAMA_KEEP_ALIVE=1m`):**
```bash
chmod +x scripts/*.sh
./scripts/setup-linux.sh --install-ollama
```
*(Pass `--ollama-keep-alive 5m` to customize VRAM unload timeout, or `none` to skip the drop-in.)*

**With local Ollama already installed (user-space only, no `sudo`):**
```bash
chmod +x scripts/*.sh
./scripts/setup-linux.sh
```

**With an external OpenAI-compatible API (skip Ollama, no `sudo`):**
```bash
cp config/.env.example config/.env
# Edit config/.env: set OPENAI_API_URL, OPENAI_API_KEY, MODEL_NAME, EMBEDDER_MODEL
chmod +x scripts/*.sh
./scripts/setup-linux.sh --skip-ollama
```

`setup-linux.sh` performs these steps idempotently:
1. Syncs the root `uv` environment (`falkordb`, `falkordblite`, `graphiti-core[falkordb]>=1.0.0rc1`).
2. Creates `config/.env` from `config/.env.example` if missing.
3. Shallow-clones `https://github.com/getzep/graphiti.git` at `v1.0.0rc1` (override via `--graphiti-ref <ref>`) into `vendor/graphiti`, runs `uv sync` in `vendor/graphiti/mcp_server`, and installs the checked-out `graphiti-core[falkordb]` package in editable mode inside `vendor/graphiti/mcp_server/.venv`.
4. With `--install-ollama`, installs Ollama (if missing), configures `OLLAMA_KEEP_ALIVE`, and starts `ollama.service`; then pulls `qwen2.5:7b` and `qwen3-embedding:0.6b` and builds `graphiti-llm` / `graphiti-embed` from `ollama/Modelfile.*` (unless `--skip-ollama`).
5. Renders `systemd/*.service.template` into `~/.config/systemd/user/`, enables all three units (`falkordb`, `graphiti-mcp`, `graphiti-inspector`), starts them, and waits for health endpoints (unless `--no-systemd`).

### 3. Optional: Limit Ollama VRAM Retention
If you installed Ollama separately (without `--install-ollama`) and want models to unload quickly when idle:
```bash
sudo systemctl edit ollama.service
```
Add:
```ini
[Service]
Environment="OLLAMA_KEEP_ALIVE=1m"
```
Then reload and restart Ollama:
```bash
sudo systemctl daemon-reload && sudo systemctl restart ollama.service
```

### 4. Manual / No-systemd Run Mode
If your environment cannot use `systemd --user`, run `./scripts/setup-linux.sh --no-systemd` and start the three processes in separate terminals or a tmux session:
```bash
# Terminal 1 — FalkorDB
./scripts/run-falkordb.sh

# Terminal 2 — Graphiti MCP Server
set -a && source config/.env && set +a
uv --project vendor/graphiti/mcp_server run --no-sync vendor/graphiti/mcp_server/main.py \
  --config "$PWD/config/config-local-ollama-falkordb.yaml"

# Terminal 3 — Visual Graph Inspector
uv run graph_inspector.py
```

---

## Verification

Run the built-in status script:
```bash
./scripts/status.sh
```

Expected healthy checks:
- `falkordb.service`, `graphiti-mcp.service`, `graphiti-inspector.service` all report `active`
- `http://127.0.0.1:8000/health` returns HTTP 200 JSON (`"status": "healthy"`)
- `http://127.0.0.1:3000/health` returns `{"status": "healthy", "service": "graphiti-inspector"}`
- `127.0.0.1:6379` reports `listening`

Start / stop / update commands:
```bash
./scripts/start.sh
./scripts/stop.sh
./scripts/setup-linux.sh --update-graphiti
# Or switch to another tag/branch (for example, after v1.0.0 releases):
# ./scripts/setup-linux.sh --update-graphiti --graphiti-ref v1.0.0
```

---

## Connecting MCP Clients

Point your IDE / agent MCP configuration at the local HTTP endpoint:

```json
{
  "mcpServers": {
    "graphiti-memory": {
      "serverUrl": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

Or for clients using `url`:
```json
{
  "mcpServers": {
    "graphiti-memory": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

---

## Configuring Global Agent Instructions

Registering the MCP server only exposes `add_memory`, `search_nodes`, `search_memory_facts`, and `get_episodes` — without explicit behavioral rules, most agents will rarely query or update memory on their own.

Append the template at [`templates/agent-memory-instructions.md`](templates/agent-memory-instructions.md) to your coding agent's **global rules / instructions file**, and replace `<path-to-repo>` with your actual checkout directory:

| Client / Agent | Common Global Rules File |
| --- | --- |
| Antigravity / Gemini CLI | `~/.gemini/GEMINI.md` |
| Claude Code | `~/.claude/CLAUDE.md` |
| OpenAI Codex CLI | `~/.codex/AGENTS.md` |
| Cursor / Windsurf | User Rules (or `.cursor/rules/` per repo) |

Example append command (Linux / WSL2):
```bash
cat templates/agent-memory-instructions.md >> ~/.claude/CLAUDE.md
# Or copy into ~/.gemini/GEMINI.md / ~/.codex/AGENTS.md and replace <path-to-repo>
```

Key behaviors enforced by the template:
1. Search `search_nodes` + `search_memory_facts` before non-trivial tasks.
2. Save durable preferences, architectures, and procedures proactively via `add_memory` without storing secrets.
3. Explicitly pass `group_id: "main"` / `group_ids: ["main"]` on every tool call (required in Graphiti 1.0) and explicitly name repositories/services in `episode_body`.
4. Degrade gracefully if `graphiti-memory` is offline instead of blocking user work.

---

## Windows + WSL2 Helper Scripts

WSL2 stops background user services automatically when no WSL session stays open. The scripts in `windows/` manage a hidden keepalive (`wsl.exe -d <Distro> -- sleep infinity`) and bridge localhost ports cleanly:

```powershell
# Start WSL2 keepalive + FalkorDB + Graphiti MCP + Visual Inspector
.\windows\start-graphiti-mcp.ps1 -Distro Ubuntu-24.04

# Open the visual inspector in your default browser (auto-starts stack if needed)
.\windows\open-graphiti-inspector.ps1 -Distro Ubuntu-24.04

# Gracefully stop systemd services and tear down the keepalive
.\windows\stop-graphiti-mcp.ps1 -Distro Ubuntu-24.04
```

You can register `windows\start-graphiti-mcp.ps1` as an At-Logon Task Scheduler action (`powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "<path>\windows\start-graphiti-mcp.ps1"`) so the MCP server starts automatically when Windows boots.

---

## Troubleshooting & Security Rules

- **Never commit secrets or graph state:** `config/.env`, `vendor/`, and `data/` are gitignored; keep API keys and tokens only in `config/.env` (never store secrets inside Graphiti episodes).
- **Port conflicts on `6379`, `8000`, or `3000`:** Override ports in `config/.env` / systemd templates or inspect listeners via `ss -ltnp`.
- **WSL2 line endings:** Shell scripts must keep LF line endings (enforced by `.gitattributes`). If a script fails with `$'\r': command not found`, run `sed -i 's/\r$//' scripts/*.sh`.
- **Slow extraction on local Ollama:** Keep `SEMAPHORE_LIMIT=1` in `config/.env`; check `journalctl --user -u graphiti-mcp.service -n 50 --no-pager` for model/JSON-schema errors.
- **Standalone Inspector only (no MCP/FalkorDB runtime):** On Windows/macOS connecting to an existing FalkorDB over TCP/SSH tunnel, you can run `uvx --from git+https://github.com/krazyito65/graphiti-falkordb-inspector.git graphiti-falkordb-inspector`.
