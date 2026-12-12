# Persistent Memory (Graphiti MCP)

Use the `graphiti-memory` MCP server as your persistent knowledge graph across sessions when it is available.

## Before Starting Non-Trivial Tasks

- **Search nodes first:** Call `search_nodes` (with `group_ids: ["main"]`) to check for relevant user preferences, procedures, requirements, and prior project context (filter `entity_types` to `["Preference", "Procedure", "Requirement"]` when helpful).
- **Search facts too:** Call `search_memory_facts` (with `group_ids: ["main"]`) to find relevant relationships and factual context for the current task.
- **Inspect recent context when needed:** Use `get_episodes` (with `group_ids: ["main"]`) if recent chronological history helps.
- **Review matches carefully:** Apply retrieved preferences, procedures, and facts before making recommendations or editing code.

## Saving New or Updated Information

- **Capture durable knowledge proactively:** When the user states a persistent preference, project architecture decision, recurring workflow/procedure, or important factual relationship, save it with `add_memory`.
  - Keep `episode_body` concise and focused (split large topics into separate logical episodes).
  - Explicitly note when something updates or supersedes previous knowledge so Graphiti resolves temporal changes cleanly.
- **Never store secrets:** Do not pass API keys, passwords, tokens, private keys, or sensitive credentials into `add_memory`.

## During Your Work

- **Respect retrieved preferences and procedures:** Align tool choices, coding style, and workflow steps with established graph memory unless the user asks otherwise.
- **Explore related context:** Use `center_node_uuid` in `search_nodes` or `search_memory_facts` to traverse neighborhood relationships around a key entity.
- **Use a single unified graph (`"main"`):**
  - **Always pass `"main"` explicitly (required in Graphiti 1.0):** Graphiti 1.0 removed default groups and rejects calls without one. Pass `group_id: "main"` on single-group tools (`add_memory`, `add_triplet`, `delete_episode`, `get_entity_edge`, `delete_entity_edge`, `get_episode_entities`, `summarize_saga`) and `group_ids: ["main"]` on search/list tools (`search_nodes`, `search_memory_facts`, `get_episodes`, `build_communities`, `clear_graph`) so all preferences, workstation setup, project architecture, and cross-project lessons link together in `"main"`.
  - **Name repositories, services, and tools explicitly inside episodes:** Mention the exact repository, service, or tool name in `episode_body` (for example, `"In api-gateway..."` or `"In the local Graphiti MCP stack..."`) so Graphiti links facts to the right `Project` and `SoftwareTool` entities.
  - **Custom `group_id` only on explicit request:** Only pass a separate `group_id` if the user specifically asks for an isolated graph (valid characters: `^[a-zA-Z0-9_-]+$` — ASCII letters, digits, hyphens, and underscores only; never spaces, colons, or slashes).

## If Graphiti Is Unavailable

- **Degrade gracefully:** If `graphiti-memory` is unreachable or times out (e.g., `get_status` fails), never block the user's primary task. Proceed normally and briefly mention that the local Graphiti stack can be started by running:
  - Linux / WSL2: `<path-to-repo>/scripts/start.sh`
  - Windows + WSL2: `<path-to-repo>\windows\start-graphiti-mcp.ps1`
