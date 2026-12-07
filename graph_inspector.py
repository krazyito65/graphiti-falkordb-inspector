#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "falkordb>=1.8.0",
# ]
# ///
"""Read-only visual web inspector for local Graphiti FalkorDB graphs."""

from __future__ import annotations

import json
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from falkordb import FalkorDB

HOST = os.environ.get("GRAPH_INSPECTOR_HOST", "127.0.0.1")
PORT = int(os.environ.get("GRAPH_INSPECTOR_PORT", "3000"))
FALKORDB_HOST = os.environ.get("FALKORDB_HOST", "127.0.0.1")
FALKORDB_PORT = int(os.environ.get("FALKORDB_PORT", "6379"))
FALKORDB_PASSWORD = os.environ.get("FALKORDB_PASSWORD") or None


def get_db() -> FalkorDB:
    """Create a FalkorDB client connection."""
    return FalkorDB(host=FALKORDB_HOST, port=FALKORDB_PORT, password=FALKORDB_PASSWORD)


def _is_embedding_value(key: str, value: Any) -> bool:
    if key.endswith("_embedding"):
        return True
    if isinstance(value, (list, tuple)) and len(value) > 16:
        sample = value[:8]
        if all(isinstance(v, (int, float)) for v in sample):
            return True
    return False


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items() if not _is_embedding_value(str(k), v)}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return str(value)


def sanitize_props(raw: Any) -> dict[str, Any]:
    """Strip embedding vectors and coerce property values to JSON-safe types."""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for k, v in raw.items():
        ks = str(k)
        if _is_embedding_value(ks, v):
            continue
        cleaned[ks] = _json_safe(v)
    return cleaned


def _scalar_count(graph, cypher: str) -> int:
    try:
        res = graph.query(cypher)
        if res.result_set and res.result_set[0]:
            return int(res.result_set[0][0])
    except Exception:
        pass
    return 0


def list_graphs_summary() -> dict[str, Any]:
    """Return available FalkorDB graphs, counts, and recommended default graph."""
    db = get_db()
    names = sorted(db.list_graphs())
    summaries = []
    for name in names:
        g = db.select_graph(name)
        entities = _scalar_count(g, "MATCH (n:Entity) RETURN count(n)")
        episodes = _scalar_count(g, "MATCH (n:Episodic) RETURN count(n)")
        facts = _scalar_count(g, "MATCH ()-[r:RELATES_TO]->() RETURN count(r)")
        summaries.append({
            "name": name,
            "entities": entities,
            "episodes": episodes,
            "facts": facts,
        })

    default_graph = "main" if "main" in names else (names[0] if names else "")
    non_empty = [s for s in summaries if (s["entities"] + s["episodes"] + s["facts"]) > 0]
    if non_empty:
        main_non_empty = [s for s in non_empty if s["name"] == "main"]
        default_graph = main_non_empty[0]["name"] if main_non_empty else non_empty[0]["name"]

    return {"graphs": summaries, "default": default_graph}


def load_graph_data(name: str) -> dict[str, Any]:
    """Load sanitized nodes, edges, episodes, and facts for a named FalkorDB graph."""
    db = get_db()
    available = set(db.list_graphs())
    if name not in available:
        raise KeyError(f"Graph '{name}' not found")

    g = db.select_graph(name)
    node_res = g.query("MATCH (n) RETURN id(n) AS nid, labels(n) AS labels, properties(n) AS props")
    edge_res = g.query(
        "MATCH (a)-[r]->(b) RETURN id(r) AS eid, id(a) AS src, id(b) AS dst, type(r) AS rtype, properties(r) AS props"
    )

    nodes_by_id: dict[int, dict[str, Any]] = {}
    nodes: list[dict[str, Any]] = []
    episodes: list[dict[str, Any]] = []
    community_count = 0

    for row in node_res.result_set:
        nid = int(row[0])
        labels = [str(lbl) for lbl in (row[1] or [])]
        props = sanitize_props(row[2])

        is_episode = "Episodic" in labels
        is_community = "Community" in labels
        if is_community:
            community_count += 1

        specific_labels = [l for l in labels if l not in ("Entity", "Episodic", "Community")]
        entity_type = specific_labels[0] if specific_labels else ("Episodic" if is_episode else ("Community" if is_community else "Entity"))

        core_keys = {"uuid", "name", "labels", "group_id", "created_at", "summary", "content", "source", "source_description", "valid_at", "entity_edges"}
        extra_attrs = {k: v for k, v in props.items() if k not in core_keys}

        node_obj = {
            "id": nid,
            "uuid": props.get("uuid", str(nid)),
            "name": props.get("name") or props.get("uuid") or f"Node {nid}",
            "labels": labels,
            "entity_type": entity_type,
            "summary": props.get("summary", ""),
            "created_at": props.get("created_at", ""),
            "is_episode": is_episode,
            "is_community": is_community,
            "attributes": extra_attrs,
            "props": props,
        }
        nodes.append(node_obj)
        nodes_by_id[nid] = node_obj

        if is_episode:
            episodes.append({
                "id": nid,
                "uuid": props.get("uuid", str(nid)),
                "name": props.get("name", "Episode"),
                "created_at": props.get("created_at", ""),
                "valid_at": props.get("valid_at", ""),
                "source": props.get("source", ""),
                "source_description": props.get("source_description", ""),
                "content": props.get("content", ""),
            })

    edges: list[dict[str, Any]] = []
    facts: list[dict[str, Any]] = []
    mention_count = 0

    for row in edge_res.result_set:
        eid = int(row[0])
        src_id = int(row[1])
        dst_id = int(row[2])
        rtype = str(row[3])
        props = sanitize_props(row[4])

        src_node = nodes_by_id.get(src_id, {})
        dst_node = nodes_by_id.get(dst_id, {})
        if rtype == "MENTIONS":
            mention_count += 1

        edge_obj = {
            "id": eid,
            "uuid": props.get("uuid", str(eid)),
            "source": src_id,
            "target": dst_id,
            "source_uuid": src_node.get("uuid", ""),
            "target_uuid": dst_node.get("uuid", ""),
            "source_name": src_node.get("name", str(src_id)),
            "target_name": dst_node.get("name", str(dst_id)),
            "type": rtype,
            "name": props.get("name") or rtype,
            "fact": props.get("fact", ""),
            "created_at": props.get("created_at", ""),
            "valid_at": props.get("valid_at"),
            "invalid_at": props.get("invalid_at"),
            "expired_at": props.get("expired_at"),
            "episodes": props.get("episodes", []),
            "props": props,
        }
        edges.append(edge_obj)
        if rtype != "MENTIONS":
            facts.append(edge_obj)

    episodes.sort(key=lambda e: str(e.get("created_at") or ""), reverse=True)
    facts.sort(key=lambda f: str(f.get("created_at") or ""), reverse=True)
    nodes.sort(key=lambda n: (n["is_episode"], str(n.get("name") or "").lower()))

    entity_count = sum(1 for n in nodes if not n["is_episode"] and not n["is_community"])
    return {
        "graph": name,
        "stats": {
            "entities": entity_count,
            "episodes": len(episodes),
            "facts": len(facts),
            "mentions": mention_count,
            "communities": community_count,
        },
        "nodes": nodes,
        "edges": edges,
        "episodes": episodes,
        "facts": facts,
    }


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Graphiti FalkorDB Inspector</title>
<style>
  :root {
    --bg: #0d1117;
    --panel: #161b22;
    --panel2: #1c222b;
    --border: #30363d;
    --text: #e6edf3;
    --muted: #8b949e;
    --accent: #58a6ff;
    --green: #3fb950;
    --amber: #d29922;
    --purple: #bc8cff;
    --red: #f85149;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: 13px;
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    padding: 10px 14px;
    background: var(--panel);
    border-bottom: 1px solid var(--border);
  }
  .brand {
    font-weight: 700;
    font-size: 15px;
    letter-spacing: 0.2px;
    display: flex;
    align-items: center;
    gap: 8px;
    margin-right: 6px;
  }
  .dot {
    width: 9px; height: 9px; border-radius: 50%;
    background: var(--green);
    box-shadow: 0 0 8px var(--green);
  }
  select, input[type="text"], button {
    background: var(--panel2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 13px;
  }
  input[type="text"] { min-width: 240px; flex: 1; max-width: 360px; }
  button { cursor: pointer; font-weight: 500; }
  button:hover { border-color: var(--accent); color: #fff; }
  button.primary { background: #1f6feb; border-color: #388bfd; }
  label.toggle {
    display: inline-flex; align-items: center; gap: 6px;
    color: var(--muted); cursor: pointer; user-select: none;
  }
  .pills { display: flex; gap: 6px; margin-left: auto; flex-wrap: wrap; }
  .pill {
    padding: 3px 9px; border-radius: 999px;
    background: var(--panel2); border: 1px solid var(--border);
    font-size: 12px; color: var(--muted);
  }
  .pill strong { color: var(--text); }
  nav.tabs {
    display: flex; align-items: center; gap: 4px;
    padding: 6px 14px 0;
    background: var(--panel);
    border-bottom: 1px solid var(--border);
  }
  .tab {
    padding: 7px 14px;
    border-radius: 6px 6px 0 0;
    border: 1px solid transparent;
    border-bottom: none;
    background: transparent;
    color: var(--muted);
    cursor: pointer;
  }
  .tab.active {
    background: var(--bg);
    color: var(--text);
    border-color: var(--border);
    font-weight: 600;
  }
  .workspace {
    flex: 1;
    display: grid;
    grid-template-columns: 1fr 350px;
    min-height: 0;
  }
  .main-pane {
    position: relative;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .view { display: none; flex: 1; min-height: 0; overflow: auto; }
  .view.active { display: flex; flex-direction: column; }
  #graphWrap { position: relative; flex: 1; overflow: hidden; background: radial-gradient(circle at center, #121722 0%, #0d1117 75%); }
  canvas { display: block; width: 100%; height: 100%; cursor: grab; }
  canvas.dragging { cursor: grabbing; }
  .legend {
    position: absolute; left: 12px; bottom: 12px;
    background: rgba(22, 27, 34, 0.9);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    display: flex; flex-wrap: wrap; gap: 8px 12px;
    max-width: 72%;
    font-size: 11px;
  }
  .legend-item { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); }
  .legend-swatch { width: 10px; height: 10px; border-radius: 50%; }
  .graph-controls {
    position: absolute; right: 12px; top: 12px;
    display: flex; gap: 6px;
  }
  .hint {
    position: absolute; left: 12px; top: 12px;
    font-size: 11px; color: var(--muted);
    background: rgba(22, 27, 34, 0.8);
    padding: 4px 8px; border-radius: 6px;
    border: 1px solid var(--border);
  }
  table { width: 100%; border-collapse: collapse; }
  th, td {
    text-align: left; padding: 9px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }
  th {
    position: sticky; top: 0; background: var(--panel);
    color: var(--muted); font-weight: 600; z-index: 1;
  }
  tr:hover td { background: rgba(88, 166, 255, 0.06); cursor: pointer; }
  .badge {
    display: inline-block; padding: 2px 7px; border-radius: 999px;
    font-size: 11px; font-weight: 600;
    border: 1px solid rgba(255,255,255,0.14);
    margin-right: 4px; margin-bottom: 2px;
  }
  .aside {
    border-left: 1px solid var(--border);
    background: var(--panel);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .aside-header {
    padding: 10px 14px;
    border-bottom: 1px solid var(--border);
    font-weight: 600;
    display: flex; justify-content: space-between; align-items: center;
  }
  .aside-body {
    padding: 12px 14px;
    overflow-y: auto;
    flex: 1;
    line-height: 1.5;
  }
  .kv { margin-bottom: 10px; }
  .kv-label { font-size: 11px; text-transform: uppercase; color: var(--muted); margin-bottom: 2px; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; word-break: break-all; }
  .card {
    background: var(--panel2);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 8px 10px;
    margin-bottom: 8px;
  }
  .card.clickable { cursor: pointer; }
  .card.clickable:hover { border-color: var(--accent); }
  .copy-btn { padding: 2px 7px; font-size: 11px; margin-left: 6px; }
  .empty { padding: 28px; text-align: center; color: var(--muted); }
  @media (max-width: 900px) {
    .workspace { grid-template-columns: 1fr; grid-template-rows: 1fr 260px; }
    .aside { border-left: none; border-top: 1px solid var(--border); }
  }
</style>
</head>
<body>
<header>
  <div class="brand"><span class="dot"></span>Graphiti Inspector</div>
  <select id="graphSelect" title="Select FalkorDB graph"></select>
  <input id="searchInput" type="text" placeholder="Filter entities, facts, episodes..." />
  <label class="toggle"><input id="showEpisodes" type="checkbox" /> Show Episodes</label>
  <button id="refreshBtn" class="primary">Refresh</button>
  <div class="pills">
    <span class="pill">Entities: <strong id="statEntities">0</strong></span>
    <span class="pill">Facts: <strong id="statFacts">0</strong></span>
    <span class="pill">Episodes: <strong id="statEpisodes">0</strong></span>
  </div>
</header>

<nav class="tabs">
  <button class="tab active" data-tab="graph">Graph View</button>
  <button class="tab" data-tab="facts">Facts</button>
  <button class="tab" data-tab="entities">Entities</button>
  <button class="tab" data-tab="episodes">Episodes</button>
</nav>

<div class="workspace">
  <div class="main-pane">
    <section id="view-graph" class="view active">
      <div id="graphWrap">
        <canvas id="graphCanvas"></canvas>
        <div class="hint">Drag nodes &bull; Drag background to pan &bull; Scroll to zoom &bull; Click node or edge to inspect</div>
        <div class="graph-controls">
          <button id="fitBtn">Fit View</button>
          <button id="reheatBtn">Re-layout</button>
        </div>
        <div class="legend" id="legend"></div>
      </div>
    </section>

    <section id="view-facts" class="view">
      <table>
        <thead><tr><th>Source</th><th>Relation</th><th>Target</th><th>Fact</th><th>Valid / Invalid</th><th>UUID</th></tr></thead>
        <tbody id="factsBody"></tbody>
      </table>
    </section>

    <section id="view-entities" class="view">
      <table>
        <thead><tr><th>Name</th><th>Types</th><th>Summary</th><th>UUID</th></tr></thead>
        <tbody id="entitiesBody"></tbody>
      </table>
    </section>

    <section id="view-episodes" class="view">
      <div id="episodesList" style="padding: 12px;"></div>
    </section>
  </div>

  <aside class="aside">
    <div class="aside-header">
      <span>Inspector</span>
      <span id="inspectorKind" style="font-size:11px;color:var(--muted);">None selected</span>
    </div>
    <div class="aside-body" id="inspectorBody">
      <div class="empty">Click any node, edge, fact, or episode to inspect its properties and copy its UUID.</div>
    </div>
  </aside>
</div>

<script>
const TYPE_COLORS = {
  Person: '#58a6ff',
  Hardware: '#f0883e',
  SoftwareTool: '#3fb950',
  Project: '#bc8cff',
  Preference: '#f778ba',
  Requirement: '#d29922',
  Procedure: '#39c5cf',
  Organization: '#79c0ff',
  Document: '#a5d6ff',
  Location: '#ffa657',
  Event: '#ff7b72',
  Topic: '#8b949e',
  Object: '#6e7681',
  Episodic: '#d2a8ff',
  Community: '#56d364',
  Entity: '#9da7b3'
};

let state = {
  graphName: '',
  data: null,
  filter: '',
  showEpisodes: false,
  selected: null,
  simNodes: [],
  simEdges: [],
  nodeMap: new Map(),
  cam: { x: 0, y: 0, zoom: 1 },
  dragNode: null,
  panStart: null,
  moved: false
};

function colorFor(type) {
  return TYPE_COLORS[type] || TYPE_COLORS.Entity;
}

function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
}

function copyText(text, btn) {
  navigator.clipboard.writeText(text).then(() => {
    const old = btn.textContent;
    btn.textContent = 'Copied!';
    setTimeout(() => { btn.textContent = old; }, 1100);
  });
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function init() {
  const meta = await fetchJson('/api/graphs');
  const sel = document.getElementById('graphSelect');
  sel.innerHTML = '';
  for (const g of meta.graphs) {
    const opt = document.createElement('option');
    opt.value = g.name;
    opt.textContent = `${g.name} (${g.entities} entities, ${g.facts} facts)`;
    sel.appendChild(opt);
  }
  state.graphName = meta.default || (meta.graphs[0] && meta.graphs[0].name) || '';
  sel.value = state.graphName;
  if (state.graphName) await loadGraph(state.graphName);
}

async function loadGraph(name) {
  state.graphName = name;
  state.data = await fetchJson(`/api/graph?name=${encodeURIComponent(name)}`);
  document.getElementById('statEntities').textContent = state.data.stats.entities;
  document.getElementById('statFacts').textContent = state.data.stats.facts;
  document.getElementById('statEpisodes').textContent = state.data.stats.episodes;
  rebuildViews();
  initSimulation();
}

function matchesFilter(text) {
  if (!state.filter) return true;
  return String(text || '').toLowerCase().includes(state.filter);
}

function rebuildViews() {
  if (!state.data) return;
  const f = state.filter;

  const fb = document.getElementById('factsBody');
  const facts = state.data.facts.filter(item =>
    !f || [item.source_name, item.name, item.target_name, item.fact, item.uuid].some(matchesFilter)
  );
  fb.innerHTML = facts.length ? facts.map(item => `
    <tr data-fact-uuid="${esc(item.uuid)}">
      <td><strong>${esc(item.source_name)}</strong></td>
      <td><span class="badge">${esc(item.name)}</span></td>
      <td><strong>${esc(item.target_name)}</strong></td>
      <td>${esc(item.fact)}</td>
      <td style="font-size:11px;color:var(--muted)">${esc(item.valid_at || '-')}${item.invalid_at ? '<br>inv: ' + esc(item.invalid_at) : ''}</td>
      <td class="mono">${esc(item.uuid.slice(0,8))}... <button class="copy-btn" data-copy="${esc(item.uuid)}">Copy</button></td>
    </tr>`).join('') : `<tr><td colspan="6" class="empty">No matching facts.</td></tr>`;

  const eb = document.getElementById('entitiesBody');
  const entities = state.data.nodes.filter(n => !n.is_episode && !n.is_community).filter(n =>
    !f || [n.name, n.summary, n.uuid, ...(n.labels || [])].some(matchesFilter)
  );
  eb.innerHTML = entities.length ? entities.map(n => `
    <tr data-node-uuid="${esc(n.uuid)}">
      <td><strong>${esc(n.name)}</strong></td>
      <td>${(n.labels || []).filter(l => l !== 'Entity').map(l => `<span class="badge" style="background:${colorFor(l)}22;color:${colorFor(l)};border-color:${colorFor(l)}55">${esc(l)}</span>`).join('') || '<span class="badge">Entity</span>'}</td>
      <td>${esc(n.summary)}</td>
      <td class="mono">${esc(n.uuid.slice(0,8))}... <button class="copy-btn" data-copy="${esc(n.uuid)}">Copy</button></td>
    </tr>`).join('') : `<tr><td colspan="4" class="empty">No matching entities.</td></tr>`;

  const epEl = document.getElementById('episodesList');
  const eps = state.data.episodes.filter(ep =>
    !f || [ep.name, ep.content, ep.source_description, ep.uuid].some(matchesFilter)
  );
  epEl.innerHTML = eps.length ? eps.map(ep => `
    <div class="card clickable" data-ep-uuid="${esc(ep.uuid)}">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
        <strong>${esc(ep.name)}</strong>
        <span style="font-size:11px;color:var(--muted)">${esc(ep.created_at)} &bull; ${esc(ep.source || 'text')} (${esc(ep.source_description || '')})</span>
      </div>
      <div style="margin-bottom:6px;white-space:pre-wrap;">${esc(ep.content)}</div>
      <div class="mono" style="color:var(--muted)">UUID: ${esc(ep.uuid)} <button class="copy-btn" data-copy="${esc(ep.uuid)}">Copy</button></div>
    </div>`).join('') : `<div class="empty">No matching episodes.</div>`;
}

function initSimulation() {
  if (!state.data) return;
  const canvas = document.getElementById('graphCanvas');
  const rect = canvas.parentElement.getBoundingClientRect();
  const w = Math.max(rect.width, 400);
  const h = Math.max(rect.height, 300);

  const visibleNodes = state.data.nodes.filter(n => {
    if (!state.showEpisodes && n.is_episode) return false;
    if (n.is_community) return false;
    if (state.filter && ![n.name, n.summary, ...(n.labels || [])].some(matchesFilter)) return false;
    return true;
  });
  const allowedIds = new Set(visibleNodes.map(n => n.id));
  const visibleEdges = state.data.edges.filter(e => {
    if (!state.showEpisodes && e.type === 'MENTIONS') return false;
    return allowedIds.has(e.source) && allowedIds.has(e.target);
  });

  state.simNodes = visibleNodes.map((n, i) => {
    const angle = (i / Math.max(1, visibleNodes.length)) * Math.PI * 2;
    const radius = Math.min(w, h) * 0.28;
    return {
      ...n,
      x: Math.cos(angle) * radius + (Math.random() - 0.5) * 30,
      y: Math.sin(angle) * radius + (Math.random() - 0.5) * 30,
      vx: 0,
      vy: 0,
      r: n.is_episode ? 14 : 18
    };
  });
  state.nodeMap = new Map(state.simNodes.map(n => [n.id, n]));
  state.simEdges = visibleEdges.map(e => ({
    ...e,
    s: state.nodeMap.get(e.source),
    t: state.nodeMap.get(e.target)
  })).filter(e => e.s && e.t);

  const seenTypes = [...new Set(state.simNodes.map(n => n.entity_type))];
  document.getElementById('legend').innerHTML = seenTypes.map(t =>
    `<span class="legend-item"><span class="legend-swatch" style="background:${colorFor(t)}"></span>${esc(t)}</span>`
  ).join('');

  state.cam = { x: 0, y: 0, zoom: 1 };
  for (let i = 0; i < 140; i++) stepSimulation(0.85);
  fitView();
}

function stepSimulation(alpha = 0.4) {
  const nodes = state.simNodes;
  const edges = state.simEdges;
  const nLen = nodes.length;
  for (let i = 0; i < nLen; i++) {
    const a = nodes[i];
    for (let j = i + 1; j < nLen; j++) {
      const b = nodes[j];
      let dx = b.x - a.x;
      let dy = b.y - a.y;
      let dist2 = dx * dx + dy * dy + 0.01;
      let dist = Math.sqrt(dist2);
      const repulse = 4200 / dist2;
      const fx = (dx / dist) * repulse * alpha;
      const fy = (dy / dist) * repulse * alpha;
      a.vx -= fx; a.vy -= fy;
      b.vx += fx; b.vy += fy;
    }
  }
  for (const e of edges) {
    const dx = e.t.x - e.s.x;
    const dy = e.t.y - e.s.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    const targetLen = e.type === 'MENTIONS' ? 140 : 170;
    const force = (dist - targetLen) * 0.03 * alpha;
    const fx = (dx / dist) * force;
    const fy = (dy / dist) * force;
    e.s.vx += fx; e.s.vy += fy;
    e.t.vx -= fx; e.t.vy -= fy;
  }
  for (const n of nodes) {
    if (n === state.dragNode) continue;
    n.vx += -n.x * 0.008 * alpha;
    n.vy += -n.y * 0.008 * alpha;
    n.vx *= 0.82;
    n.vy *= 0.82;
    n.x += n.vx;
    n.y += n.vy;
  }
}

function fitView() {
  const canvas = document.getElementById('graphCanvas');
  const w = canvas.width / (window.devicePixelRatio || 1);
  const h = canvas.height / (window.devicePixelRatio || 1);
  if (!state.simNodes.length) {
    state.cam = { x: 0, y: 0, zoom: 1 };
    return;
  }
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const n of state.simNodes) {
    minX = Math.min(minX, n.x - 40);
    maxX = Math.max(maxX, n.x + 40);
    minY = Math.min(minY, n.y - 40);
    maxY = Math.max(maxY, n.y + 40);
  }
  const gw = Math.max(120, maxX - minX);
  const gh = Math.max(120, maxY - minY);
  const zoom = Math.min(1.5, Math.max(0.35, Math.min((w - 80) / gw, (h - 80) / gh)));
  state.cam.x = (minX + maxX) / 2;
  state.cam.y = (minY + maxY) / 2;
  state.cam.zoom = zoom;
}

function screenToWorld(sx, sy) {
  const canvas = document.getElementById('graphCanvas');
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  return {
    x: (sx - w / 2) / state.cam.zoom + state.cam.x,
    y: (sy - h / 2) / state.cam.zoom + state.cam.y
  };
}

function renderGraph() {
  const canvas = document.getElementById('graphCanvas');
  const dpr = window.devicePixelRatio || 1;
  const cw = canvas.clientWidth;
  const ch = canvas.clientHeight;
  if (cw > 0 && ch > 0 && (canvas.width !== Math.floor(cw * dpr) || canvas.height !== Math.floor(ch * dpr))) {
    canvas.width = Math.floor(cw * dpr);
    canvas.height = Math.floor(ch * dpr);
  }
  const ctx = canvas.getContext('2d');
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, cw, ch);

  if (document.getElementById('view-graph').classList.contains('active')) {
    stepSimulation(0.18);
  }

  ctx.translate(cw / 2, ch / 2);
  ctx.scale(state.cam.zoom, state.cam.zoom);
  ctx.translate(-state.cam.x, -state.cam.y);

  for (const e of state.simEdges) {
    const isSel = state.selected && state.selected.kind === 'edge' && state.selected.item.uuid === e.uuid;
    ctx.strokeStyle = isSel ? '#f0883e' : (e.type === 'MENTIONS' ? 'rgba(188,140,255,0.28)' : 'rgba(139,148,158,0.45)');
    ctx.lineWidth = isSel ? 2.6 : 1.4;
    ctx.beginPath();
    ctx.moveTo(e.s.x, e.s.y);
    ctx.lineTo(e.t.x, e.t.y);
    ctx.stroke();

    const dx = e.t.x - e.s.x, dy = e.t.y - e.s.y;
    const dist = Math.hypot(dx, dy) || 1;
    const ux = dx / dist, uy = dy / dist;
    const ax = e.t.x - ux * (e.t.r + 4), ay = e.t.y - uy * (e.t.r + 4);
    ctx.fillStyle = ctx.strokeStyle;
    ctx.beginPath();
    ctx.moveTo(ax, ay);
    ctx.lineTo(ax - ux * 7 + uy * 4, ay - uy * 7 - ux * 4);
    ctx.lineTo(ax - ux * 7 - uy * 4, ay - uy * 7 + ux * 4);
    ctx.closePath();
    ctx.fill();

    if (state.cam.zoom > 0.55) {
      const mx = (e.s.x + e.t.x) / 2;
      const my = (e.s.y + e.t.y) / 2;
      ctx.font = '10px sans-serif';
      ctx.fillStyle = isSel ? '#f0883e' : '#8b949e';
      ctx.textAlign = 'center';
      ctx.fillText(e.name, mx, my - 4);
    }
  }

  for (const n of state.simNodes) {
    const isSel = state.selected && state.selected.kind === 'node' && state.selected.item.uuid === n.uuid;
    const col = colorFor(n.entity_type);
    ctx.beginPath();
    ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2);
    ctx.fillStyle = col + 'cc';
    ctx.fill();
    ctx.lineWidth = isSel ? 3.5 : 1.5;
    ctx.strokeStyle = isSel ? '#ffffff' : col;
    ctx.stroke();

    ctx.font = isSel ? 'bold 12px sans-serif' : '11px sans-serif';
    ctx.fillStyle = '#e6edf3';
    ctx.textAlign = 'center';
    const label = n.name.length > 26 ? n.name.slice(0, 24) + '...' : n.name;
    ctx.fillText(label, n.x, n.y + n.r + 13);
  }

  ctx.restore();
  requestAnimationFrame(renderGraph);
}

function showInspector(kind, item) {
  state.selected = { kind, item };
  document.getElementById('inspectorKind').textContent = kind.toUpperCase();
  const body = document.getElementById('inspectorBody');

  if (kind === 'node') {
    const related = state.data.facts.filter(f => f.source_uuid === item.uuid || f.target_uuid === item.uuid);
    body.innerHTML = `
      <div class="kv"><div class="kv-label">Name</div><strong>${esc(item.name)}</strong></div>
      <div class="kv"><div class="kv-label">Labels</div>${(item.labels || []).map(l => `<span class="badge" style="color:${colorFor(l)}">${esc(l)}</span>`).join('')}</div>
      <div class="kv"><div class="kv-label">UUID</div><div class="mono">${esc(item.uuid)} <button class="copy-btn" data-copy="${esc(item.uuid)}">Copy</button></div></div>
      ${item.summary ? `<div class="kv"><div class="kv-label">Summary</div><div style="white-space:pre-wrap">${esc(item.summary)}</div></div>` : ''}
      ${item.props && item.props.content ? `<div class="kv"><div class="kv-label">Content</div><div style="white-space:pre-wrap">${esc(item.props.content)}</div></div>` : ''}
      ${Object.keys(item.attributes || {}).length ? `<div class="kv"><div class="kv-label">Attributes</div><pre class="mono card">${esc(JSON.stringify(item.attributes, null, 2))}</pre></div>` : ''}
      <div class="kv"><div class="kv-label">Connected Facts (${related.length})</div>
        ${related.map(f => `<div class="card clickable" data-fact-uuid="${esc(f.uuid)}"><strong>${esc(f.source_name)}</strong> <span class="badge">${esc(f.name)}</span> <strong>${esc(f.target_name)}</strong><div style="color:var(--muted);margin-top:3px">${esc(f.fact)}</div></div>`).join('') || '<div style="color:var(--muted)">None</div>'}
      </div>`;
  } else if (kind === 'edge') {
    body.innerHTML = `
      <div class="kv"><div class="kv-label">Relation</div><span class="badge">${esc(item.name)}</span> (${esc(item.type)})</div>
      <div class="kv"><div class="kv-label">Endpoints</div><strong>${esc(item.source_name)}</strong> &rarr; <strong>${esc(item.target_name)}</strong></div>
      ${item.fact ? `<div class="kv"><div class="kv-label">Fact</div><div class="card">${esc(item.fact)}</div></div>` : ''}
      <div class="kv"><div class="kv-label">UUID</div><div class="mono">${esc(item.uuid)} <button class="copy-btn" data-copy="${esc(item.uuid)}">Copy</button></div></div>
      <div class="kv"><div class="kv-label">Timestamps</div>
        <div class="mono">created: ${esc(item.created_at || '-')}<br>valid_at: ${esc(item.valid_at || '-')}<br>invalid_at: ${esc(item.invalid_at || '-')}<br>expired_at: ${esc(item.expired_at || '-')}</div>
      </div>`;
  } else if (kind === 'episode') {
    body.innerHTML = `
      <div class="kv"><div class="kv-label">Episode</div><strong>${esc(item.name)}</strong></div>
      <div class="kv"><div class="kv-label">UUID</div><div class="mono">${esc(item.uuid)} <button class="copy-btn" data-copy="${esc(item.uuid)}">Copy</button></div></div>
      <div class="kv"><div class="kv-label">Metadata</div><div class="mono">created: ${esc(item.created_at)}<br>source: ${esc(item.source)} (${esc(item.source_description)})</div></div>
      <div class="kv"><div class="kv-label">Content</div><div class="card" style="white-space:pre-wrap">${esc(item.content)}</div></div>`;
  }
}

document.getElementById('graphSelect').addEventListener('change', e => loadGraph(e.target.value));
document.getElementById('refreshBtn').addEventListener('click', () => state.graphName && loadGraph(state.graphName));
document.getElementById('searchInput').addEventListener('input', e => {
  state.filter = e.target.value.trim().toLowerCase();
  rebuildViews();
  initSimulation();
});
document.getElementById('showEpisodes').addEventListener('change', e => {
  state.showEpisodes = e.target.checked;
  initSimulation();
});
document.getElementById('fitBtn').addEventListener('click', fitView);
document.getElementById('reheatBtn').addEventListener('click', initSimulation);

document.querySelectorAll('.tab').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('view-' + btn.dataset.tab).classList.add('active');
  });
});

document.body.addEventListener('click', e => {
  const copyBtn = e.target.closest('[data-copy]');
  if (copyBtn) {
    e.stopPropagation();
    copyText(copyBtn.dataset.copy, copyBtn);
    return;
  }
  const factEl = e.target.closest('[data-fact-uuid]');
  if (factEl && state.data) {
    const f = state.data.facts.find(x => x.uuid === factEl.dataset.factUuid);
    if (f) showInspector('edge', f);
    return;
  }
  const nodeEl = e.target.closest('[data-node-uuid]');
  if (nodeEl && state.data) {
    const n = state.data.nodes.find(x => x.uuid === nodeEl.dataset.nodeUuid);
    if (n) showInspector('node', n);
    return;
  }
  const epEl = e.target.closest('[data-ep-uuid]');
  if (epEl && state.data) {
    const ep = state.data.episodes.find(x => x.uuid === epEl.dataset.epUuid);
    if (ep) showInspector('episode', ep);
  }
});

const canvas = document.getElementById('graphCanvas');
function distPointToSeg(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1;
  const l2 = dx * dx + dy * dy;
  if (l2 === 0) return Math.hypot(px - x1, py - y1);
  let t = ((px - x1) * dx + (py - y1) * dy) / l2;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

canvas.addEventListener('mousedown', e => {
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const wpt = screenToWorld(sx, sy);
  state.moved = false;
  for (let i = state.simNodes.length - 1; i >= 0; i--) {
    const n = state.simNodes[i];
    if (Math.hypot(wpt.x - n.x, wpt.y - n.y) <= n.r + 4) {
      state.dragNode = n;
      canvas.classList.add('dragging');
      return;
    }
  }
  state.panStart = { sx, sy, cx: state.cam.x, cy: state.cam.y };
  canvas.classList.add('dragging');
});

window.addEventListener('mousemove', e => {
  if (!state.dragNode && !state.panStart) return;
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  state.moved = true;
  if (state.dragNode) {
    const wpt = screenToWorld(sx, sy);
    state.dragNode.x = wpt.x;
    state.dragNode.y = wpt.y;
    state.dragNode.vx = 0;
    state.dragNode.vy = 0;
  } else if (state.panStart) {
    state.cam.x = state.panStart.cx - (sx - state.panStart.sx) / state.cam.zoom;
    state.cam.y = state.panStart.cy - (sy - state.panStart.sy) / state.cam.zoom;
  }
});

window.addEventListener('mouseup', e => {
  if (state.dragNode && !state.moved) {
    showInspector('node', state.dragNode);
  } else if (state.panStart && !state.moved) {
    const rect = canvas.getBoundingClientRect();
    const wpt = screenToWorld(e.clientX - rect.left, e.clientY - rect.top);
    let bestEdge = null, bestDist = 10 / state.cam.zoom;
    for (const edge of state.simEdges) {
      const d = distPointToSeg(wpt.x, wpt.y, edge.s.x, edge.s.y, edge.t.x, edge.t.y);
      if (d < bestDist) { bestDist = d; bestEdge = edge; }
    }
    if (bestEdge) showInspector('edge', bestEdge);
  }
  state.dragNode = null;
  state.panStart = null;
  canvas.classList.remove('dragging');
});

canvas.addEventListener('wheel', e => {
  e.preventDefault();
  const factor = e.deltaY < 0 ? 1.12 : 0.89;
  state.cam.zoom = Math.min(3.5, Math.max(0.25, state.cam.zoom * factor));
}, { passive: false });

init().catch(err => {
  document.getElementById('inspectorBody').innerHTML = `<div class="empty" style="color:var(--red)">Failed to load graphs: ${esc(err.message)}</div>`;
});
requestAnimationFrame(renderGraph);
</script>
</body>
</html>
"""


class InspectorHandler(BaseHTTPRequestHandler):
    """HTTP handler serving the Graph Inspector UI and read-only JSON API."""

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep systemd logs quiet on routine requests

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status: int, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/health":
                self._send_json(HTTPStatus.OK, {"status": "healthy", "service": "graphiti-inspector"})
            elif parsed.path == "/api/graphs":
                self._send_json(HTTPStatus.OK, list_graphs_summary())
            elif parsed.path == "/api/graph":
                qs = parse_qs(parsed.query)
                name = (qs.get("name") or [""])[0].strip()
                if not name:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing 'name' query parameter"})
                    return
                self._send_json(HTTPStatus.OK, load_graph_data(name))
            elif parsed.path in ("/", "/index.html"):
                self._send_html(HTTPStatus.OK, HTML_PAGE)
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        except KeyError as e:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(e)})
        except Exception as e:
            print(f"Inspector error handling {self.path}: {e}", file=sys.stderr, flush=True)
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})


def main() -> None:
    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer((HOST, PORT), InspectorHandler)
    print(f"Graphiti Inspector listening on http://{HOST}:{PORT}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
