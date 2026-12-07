# Graphiti FalkorDB Visual Inspector

A lightweight, read-only single-file web inspector for [Graphiti](https://github.com/getzep/graphiti) knowledge graphs stored in FalkorDB (including native `falkordblite` or Redis/FalkorDB instances).

## Features

- **Zero frontend build / single Python file:** Pure Python stdlib HTTP server + embedded HTML5 Canvas UI (`graph_inspector.py`), requiring only the `falkordb` Python client.
- **Graphiti-aware schema parsing:**
  - Distinguishes `Entity`, `Episodic`, and `Community` labels and highlights specific entity types (`Preference`, `Procedure`, `Requirement`, `Project`, etc.).
  - Extracts entity `summary` and custom node `attributes` cleanly alongside full raw properties.
  - Parses bi-temporal edge facts (`fact`, `valid_at`, `invalid_at`, `expired_at`, and linked `episodes`) plus chronological episode history.
- **Automatic embedding stripping:** Drops `*_embedding` properties and high-dimensional numeric vectors so payloads stay compact and fast to inspect.
- **Interactive graph canvas:** Pan, zoom, drag nodes, click nodes/edges to inspect details, and switch between multiple FalkorDB graphs.
- **Read-only:** Never modifies graph data, embeddings, or temporal edges.

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate   # On Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python graph_inspector.py
```

Open `http://127.0.0.1:3000` in your browser.

## Configuration

| Environment Variable | Default | Description |
| --- | --- | --- |
| `GRAPH_INSPECTOR_HOST` | `127.0.0.1` | Bind address for the web server |
| `GRAPH_INSPECTOR_PORT` | `3000` | Port for the web server |
| `FALKORDB_HOST` | `127.0.0.1` | FalkorDB / Redis host |
| `FALKORDB_PORT` | `6379` | FalkorDB / Redis port |
| `FALKORDB_PASSWORD` | _(unset)_ | Optional FalkorDB password |

## HTTP Endpoints

- `GET /` (or `/index.html`) — Visual graph inspector UI
- `GET /health` — Health check (`{"status": "healthy", "service": "graphiti-inspector"}`)
- `GET /api/graphs` — Available FalkorDB graph names, entity/episode/fact counts, and default graph selection
- `GET /api/graph?name=<graph>` — Sanitized nodes, edges, episodes, facts, and summary stats for a graph
