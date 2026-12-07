# Graphiti MCP + FalkorDB + Visual Graph Inspector

An all-in-one, `uv`-powered local setup combining:
- **FalkorDB** (running natively without Docker via `falkordblite` / `redislite`)
- **Graphiti MCP Server** (cloned & synced cleanly via `uv` into `vendor/graphiti`)
- **Visual Graph Inspector** (`graph_inspector.py` — read-only single-file HTTP + HTML5 Canvas UI)

For complete agent/developer setup instructions, systemd configuration, and troubleshooting, see **[AGENTS.md](AGENTS.md)**.

## Features

- **No Docker required:** Runs FalkorDB (`redis://127.0.0.1:6379`), Graphiti MCP (`http://127.0.0.1:8000/mcp`), and the Visual Inspector (`http://127.0.0.1:3000`) directly on Linux / WSL2 with `uv` + `systemd --user`.
- **Graphiti-aware Visual Inspector (`graph_inspector.py`):**
  - Displays `Entity`, `Episodic`, and `Community` nodes, custom attributes, and summaries.
  - Inspects bi-temporal facts (`valid_at`, `invalid_at`, `expired_at`, linked `episodes`) and episode history.
  - Strips `*_embedding` vectors automatically for fast browser rendering.
  - Interactive pan, zoom, drag-to-arrange, and graph switching.
- **Works with local Ollama or any OpenAI-compatible API:** Includes tuned Modelfiles (`qwen2.5:7b` + `qwen3-embedding:0.6b`) and `.env` overrides.

## Quick Start (Linux / WSL2)

```bash
git clone https://github.com/krazyito65/graphiti-falkordb-inspector.git ~/src/graphiti-falkordb-inspector
cd ~/src/graphiti-falkordb-inspector
chmod +x scripts/*.sh
./scripts/setup-linux.sh                   # user-space only (Ollama already running)
# or: ./scripts/setup-linux.sh --install-ollama   # also installs Ollama & sets OLLAMA_KEEP_ALIVE=1m (uses sudo)
```

Using a hosted / remote OpenAI-compatible LLM instead of local Ollama?

```bash
cp config/.env.example config/.env
# Edit config/.env with your OPENAI_API_URL, OPENAI_API_KEY, MODEL_NAME, EMBEDDER_MODEL
./scripts/setup-linux.sh --skip-ollama
```

Check service status & health:

```bash
./scripts/status.sh
```

## Agent Instructions (Recommended)

Simply adding the MCP endpoint (`http://127.0.0.1:8000/mcp`) only exposes the tools — agents still need clear instructions telling them *when* to recall and store memories (`"main"` unified graph, no secrets, graceful fallback when offline).

Copy or append **[templates/agent-memory-instructions.md](templates/agent-memory-instructions.md)** into your client's global rules file (`~/.gemini/GEMINI.md`, `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, or Cursor User Rules). See **[AGENTS.md](AGENTS.md#configuring-global-agent-instructions)** for details.

## Windows (WSL2 Helpers)

PowerShell helpers in `windows/` manage a hidden WSL2 keepalive so systemd services stay running cleanly:

```powershell
.\windows\start-graphiti-mcp.ps1 -Distro Ubuntu-24.04
.\windows\open-graphiti-inspector.ps1 -Distro Ubuntu-24.04
.\windows\stop-graphiti-mcp.ps1 -Distro Ubuntu-24.04
```

## Standalone Inspector Only

If you already have FalkorDB reachable over TCP and only want the web inspector UI:

```bash
uvx --from git+https://github.com/krazyito65/graphiti-falkordb-inspector.git graphiti-falkordb-inspector
```

## Configuration & Endpoints

| Environment Variable | Default | Description |
| --- | --- | --- |
| `GRAPH_INSPECTOR_HOST` | `127.0.0.1` | Bind address for the inspector web UI |
| `GRAPH_INSPECTOR_PORT` | `3000` | Port for the inspector web UI |
| `FALKORDB_HOST` | `127.0.0.1` | FalkorDB / Redis host |
| `FALKORDB_PORT` | `6379` | FalkorDB / Redis port |
| `FALKORDB_PASSWORD` | _(unset)_ | Optional FalkorDB password |
| `FALKORDB_DATA_DIR` | `./data` | Persistence directory (`dump.rdb` + AOF) |

See [config/.env.example](config/.env.example) for Graphiti MCP server environment variables.

### Inspector HTTP Routes

- `GET /` (or `/index.html`) — Visual graph inspector UI
- `GET /health` — Health check (`{"status": "healthy", "service": "graphiti-inspector"}`)
- `GET /api/graphs` — Available FalkorDB graph names, entity/episode/fact counts, and default graph selection
- `GET /api/graph?name=<graph>` — Sanitized nodes, edges, episodes, facts, and summary stats for a graph
