# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Dalila — LangGraph Flow Assistant

## Overview

**Dalila** is a hierarchical multi-agent system built with LangGraph that designs ABA Fusion flows from chat or specification files. Users describe flows in natural language; the system builds validated platform JSON that can be inserted directly into the canvas via a browser extension. It builds for **both** ABA Fusion canvases: **agentic flows** (Langflow, `stg-agentic.abafusion.ai/flow/`) and **automation workflows** (F-Automation, `stg-orch.abafusion.ai/automation/`); see "Two Platforms" below.

## Project Structure

```
LangGraph/
├── app/                    # FastAPI backend + LangGraph agents
│   ├── agents/
│   │   ├── hierarchy.py    # 9-node supervisor graph (design route)
│   │   └── monitor.py      # Error monitor: failing lint passes → Supabase agent_errors (write-only)
│   ├── config.py           # OpenAI API keys, model selection
│   ├── files.py            # PDF/DOCX/text extraction
│   ├── server.py           # SSE streaming, /api/chat, /api/upload, sessions, chat store
│   ├── sessions.py         # Anonymous session secrets + rate limits
│   └── static/
│       └── index.html      # Browser test UI (deprecated, use extension)
│
├── extension/              # Chrome/Firefox browser extension
│   ├── manifest.json       # MV3 manifest
│   ├── background.js       # Streaming relay (avoids HTTPS→HTTP blocking)
│   ├── content.js          # Shadow DOM widget (chat panel + launcher)
│   ├── panel.css           # Widget styling (CSS variables for brand color)
│   ├── options.html        # Extension settings page
│   └── options.js          # Settings persistence
│
├── kb/                     # Knowledge base (tiers 1–4)
│   ├── components.py       # Registry lookup, port table, per-instance ports (router routes, prompt variables)
│   ├── store.py            # Flow source: marketplace (Supabase) published workflows → registry, cards, archetypes
│   ├── ingest.py           # Export → registry variants + IR (shared by the store and the tests)
│   ├── archetypes.py       # 3 reference agents (format + explicit-rebuild only)
│   ├── patterns.py         # Pattern cards of real flows + their search (what the model reads)
│   ├── generic_components.py  # LLMStep + ResultEnvelope (embedded Python, export node shape)
│   ├── doc_search.py       # French platform guide search
│   ├── langflow_docs.py    # Search over the Langflow docs snapshot
│   ├── linter.py           # 19 validation rules
│   ├── assembler.py        # Deterministic IR → platform JSON
│   ├── tools.py            # LangChain tools bound to converse agent (agentic + automation)
│   ├── automation.py       # Automation workflows: export format, harvest, node catalog, assembler, linter, cards
│   ├── fai_guide.py        # The FAI Guide (35 automation nodes): parse, search, pitfalls
│   └── data/
│       ├── langflow_docs.json  # docs.langflow.org snapshot (72 pages, refreshed by script)
│       ├── generic_components.json  # Frozen registry entries of LLMStep + ResultEnvelope
│       ├── platform_components.json # The Langflow 1.7 native catalog: 351 components (lfx 0.2.1 index)
│       ├── fai_guide.md             # FAI Guide, the automation node reference (Fusion AI Academy)
│       ├── automation_palette.json  # Every automation node name (1,436) and its palette group
│       └── automation_nodes.json    # Frozen automation node shapes (ports, param keys, no credentials)
│
├── scripts/
│   ├── fixtures.py         # Tests' flow input: the live marketplace; exit 2 + reason when it cannot supply components
│   ├── build_generic_components.py  # Rebuild kb/data/generic_components.json
│   ├── import_platform_components.py  # Add native components from a /api/v1/all dump
│   ├── test_generic.py     # Generic flow lints/assembles, embedded code runs
│   ├── fetch_langflow_docs.py  # Refresh kb/data/langflow_docs.json from docs.langflow.org
│   ├── test_roundtrip.py   # Rebuild + lint every published flow that supplies components
│   ├── test_linter.py      # Negative and positive tests for the validation rules
│   ├── test_store.py       # Trust split, redaction gate, refresh, key guard (on published exports)
│   ├── test_catalog.py     # Offline: catalog assembles, palette relevance, scoped ports, tool mode
│   ├── test_server.py      # Gate, sessions, isolation, deletion, retention, limits (SQLite or Postgres)
│   ├── fetch_automation_palette.py  # Refresh kb/data/automation_palette.json from stg-orch
│   ├── build_automation_nodes.py    # Rebuild kb/data/automation_nodes.json from exports on disk
│   ├── test_automation.py  # Offline: detection, credential blanking, assembly, every automation lint rule
│   ├── test_automation_live.py  # Live: platform routing + one automation build
│   ├── test_monitor.py     # Offline: error monitor rows, anon insert-only write, never touches the turn
│   └── test_hierarchy.py   # End-to-end agent tests
│
├── supabase/
│   ├── agent_errors.sql    # Error log table + insert-only RLS (run once in the marketplace project)
│   └── agent_successes.sql # Success table (start/finish timestamps), same access
│
└── context/                # Documentation only (flow exports live in the marketplace)
    ├── aba_fusion_assistant_project_context.md  # developer notes, never read by an agent
    ├── guide_plateforme_agentic_ai.md  # French platform guide
    └── RoadMap
```

## Why Two Folders: `app/` vs. `context/`

- **`app/`** — The **running system**: FastAPI server, LangGraph agents, knowledge base. This is what executes when you start uvicorn.
- **`context/`** — **Documentation**: the French platform guide (read at runtime by the doc search), developer notes and the roadmap. It holds no flows: the exports the builder learns from, and that the tests rebuild, are the marketplace's published workflows (see "Flow Source" below). The former curated exports are archived in git (commit `64e5f3a`), for re-saving marketplace rows.

## Configuration

### Environment (`.env`)
```
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o  # Default; override here
SUPABASE_URL=https://<ref>.supabase.co   # marketplace (flows), anon key only
SUPABASE_ANON_KEY=...
CHAT_DATABASE_URL=postgresql://...       # conversations (Railway Postgres); unset = local SQLite
SESSION_PEPPER=...                       # signs anonymous sessions
ACCESS_TOKENS=...                        # service gate
```
`.env.example` lists the optional ones (retention, limits, refresh).

### FastAPI Server (`app/server.py`)
- Listens on `http://127.0.0.1:8000`
- Two POST endpoints:
  - `/api/chat` — plain text + mode (auto/simple/full)
  - `/api/upload` — multipart form with files + mode
- SSE streaming: `supervisor → converse/planner → assembler → linter → reply`
- `GET /api/history?thread_id=...` — replays a thread's chat text so the widget can restore it after a reload
- **Gate**: `ACCESS_TOKENS` (comma-separated) requires `Authorization: Bearer <token>` on every endpoint but `/api/health`. Empty = open, for local dev. A token shipped in the extension is not a secret, so it is a gate, not an identity.
- **Anonymous sessions** (`app/sessions.py`): users have no account. `POST /api/session` returns a random 256-bit secret signed with `SESSION_PEPPER`, once; the extension keeps it in `chrome.storage.local` and sends `X-Dalila-Session`. Threads are namespaced by an owner key derived from it (`thread_config`), so one user can never reach another's thread, even with the same access token and thread id. Nothing is stored server-side; losing the secret loses the history. Rotating the pepper ends every session.
- **Chat store**: threads persist in Postgres (`CHAT_DATABASE_URL`, a Railway database of its own, never the marketplace's) via `AsyncPostgresSaver`; without it, a local SQLite file (`CHECKPOINT_DB`). Only the latest checkpoint per thread is kept (`aprune`). Threads idle for `CHAT_RETENTION_DAYS` (30) are deleted hourly. `DELETE /api/history?thread_id=` erases one thread (the widget's "New conversation" does it for the previous one); `DELETE /api/session` erases all of a session's. A public DSN without `sslmode=require` is refused. The extension keeps its thread id in `chrome.storage.local`, so a refresh resumes the same conversation; only the chat text is replayed.
- **Limits**: per session (`CHAT_PER_MINUTE`, `CHAT_PER_DAY`), per address (`IP_PER_MINUTE`, `SESSIONS_PER_HOUR`), uploads ≤ 10 files of ≤ 5 MB. In memory, per process.
- **Flow status**: `GET /api/flows/status` (gated) lists what was learned from the marketplace and why a flow was skipped.
- **Deploy**: single instance (the limits and flow cache are per process); Railway refuses to start without `ACCESS_TOKENS`, `SESSION_PEPPER` and `CHAT_DATABASE_URL`. See DEPLOY.md.

### Models (`app/config.py`)
Each agent has its own model via `get_llm(agent, ...)`: supervisor, converse and reply use `OPENAI_MODEL` (`gpt-4o`); clarifier, planner and matcher default to `gpt-6-sol`. Override any with `MODEL_SUPERVISOR` / `MODEL_CONVERSE` / `MODEL_CLARIFIER` / `MODEL_PLANNER` / `MODEL_MATCHER` / `MODEL_REPLY` (and the error monitor's triage with `MODEL_MONITOR`). The GPT-5/GPT-6/o-series reject any `temperature` but the default, so `get_llm` omits it for those families. `/api/health` lists the active models.

### LangGraph Hierarchy (`app/agents/hierarchy.py`)
Nine nodes (`build_flow_graph`): `supervisor → converse → END`, or `supervisor → clarify → (END | planner → matcher → assembler → linter → (reply | repair → matcher))`:
1. **supervisor** — Routes to converse or design based on the request (or forced mode), and picks the platform (agentic or automation)
2. **converse** — Q&A with KB tools (lookup, archetypes, doc search)
3. **clarify** — Scores the spec and asks questions until it is ≥90% sure (see "Clarify Before Building")
4. **planner** — Designs the stages from scratch for the request, informed by the closest pattern cards and Langflow docs (`base_archetype` only when a reference agent is named)
5. **matcher** — Generates component IR (nodes + edges)
6. **assembler** — Deterministic IR → platform JSON
7. **linter** — Validates (19 rules: empty flow, orphan nodes, type mismatch, fan-in, router routes, model-node roles, etc.) plus the business-logic gate below
8. **repair** — Increments counter; loops back to matcher on lint failure (max 2 repairs)
9. **reply** — Summarizes the built flow in the user's language

### Error Monitor (`app/agents/monitor.py`)
A watcher outside the graph: `_run_stream` hands every node update to a `TurnMonitor`, so `hierarchy.py` knows nothing of it.
- **What it records:** every lint pass that failed (a `linter` update with `ok: false`, or the assembler's `assembly failed`), including passes a later repair fixed: one row per error, with `attempt` (repair count), `fixed_later` (the turn's final lint was ok; null when the client left first), platform, node types, warning codes and a `fingerprint` (code + message with names and numbers stripped) for grouping repeats. Crashes and swallowed exceptions are not recorded.
- **Triage:** one model call per turn (`MODEL_MONITOR`, default `OPENAI_MODEL`, kept out of `AGENT_MODELS` and `/api/health`) adds `likely_cause` and `blame` (planner, matcher, registry, assembler, linter_rule). It sees error codes, messages and component types only, never user text. If it fails, the rows are saved without a cause.
- **Where:** the marketplace Supabase, table `agent_errors` (`supabase/agent_errors.sql`), written with the same anon key through `store._client()`, `Prefer: return=minimal`. RLS grants anon INSERT only: no SELECT, UPDATE, DELETE. The anon key is public, so anyone could insert junk rows; the CHECK constraints bound them. No owner key is stored, only a hash of the thread id.
- **Dalila is blind to it:** write-only, nothing read back, cached, exposed or fed to an agent. Another service reads the table. It runs as a background task after the stream (also when the client disconnects) and never fails or delays a turn: failures are logged by exception type only. `ERROR_LOG=off` disables it.
- **Successes:** a turn where every agent ran through to the reply with a flow built and a clean final lint writes one row to `agent_successes` (`supabase/agent_successes.sql`): `started_at` (the turn began) and `finished_at`, nothing else. A clarify-only turn, a question, a build still failing lint after the repairs, or a client gone before the final state was read records none.
- Retention: anon cannot delete; the migration has an optional `pg_cron` job (90 days).

### Knowledge Base (`kb/`)
Four tiers of lookup, all called by the converse agent's tools:

| Tier | File | Purpose | Speed |
|------|------|---------|-------|
| 1 | `components.py` | Registry: exact-match component types, variants, ports (trusted marketplace flows + generic) | ~0ms |
| 2 | `archetypes.py` | 3 reference agents: JSON format + Q&A; a template only on an explicit "rebuild X" | ~0ms |
| 2b | `patterns.py` | Pattern cards of every published marketplace flow; top 1–2 go to planner and matcher | ~1ms |
| 3 | `doc_search.py` | Semantic search over the French platform guide | ~100ms |
| 3b | `langflow_docs.py` | Keyword search over the Langflow docs snapshot | ~5ms |
| 4 | `linter.py` | Validation rules, no lookup | ~1ms |

**Assembler** (`kb/assembler.py`): Takes IR (nodes + logical edges) and produces the exact platform JSON, byte-faithful to the original exports. Handles:
- Edge ID encoding (replaces `"` with U+0153, platform quirk)
- Canvas layering (longest-path layout for left-to-right rendering)
- Custom component code preservation (up to 74KB embedded Python)

### Browser Extension (`extension/`)
Injects a floating widget into the ABA Fusion canvas page (`https://*.abafusion.ai/*`):
- **Robot launcher** — a 72px robot fixed bottom-right that toggles the panel. It never moves; its head, visor and eyes turn toward the cursor (`lookTick` in `content.js`, layers in `panel.css`). Antenna pulses and eyes scan while a request runs; smile widens when the chat is open; tracking is off under `prefers-reduced-motion`
- **Mode selector** — Auto / Simple Q&A / Build Flow
- **File attachment** — `.txt`, `.md`, `.json`, `.pdf`, `.docx` up to 5MB each
- **Insert to canvas** — with a flow open (`/flow/<id>`), adds the built nodes and edges to *that* flow, below its existing nodes (`GET` + `PATCH /api/v1/flows/<id>`), then reloads the same page; with no flow open, creates a new flow (`POST /api/v1/flows/`) in the current project. Uses your logged-in session
- **Settings** — server URL, platform API key (optional)

## Two Platforms: Agentic and Automation

ABA Fusion has two canvases, with different formats, nodes and APIs. One graph serves both: `FlowState.platform` says which one a turn builds for, and planner, matcher, assembler, linter and reply branch on it (`automation_*` functions in `hierarchy.py`, `kb/automation.py`).

| | Agentic | Automation |
|---|---|---|
| Canvas | `stg-agentic.abafusion.ai/flow/<id>` | `stg-orch.abafusion.ai/automation/<id>` |
| Product | Langflow 1.7 | F-Automation (Fusion AI) |
| Export | `{name, data: {nodes, edges}}`, embedded Python | `[{name, variables, secrets, nodes, connections}]`, no code: a node is `data.name` + `parameters` |
| Catalog | registry + Langflow catalog | FAI Guide (35 documented), automation flows' node shapes, palette (1,436 names) |
| Knowledge | Langflow docs snapshot | `kb/data/fai_guide.md` |
| Insert | `/api/v1/flows` | `/graphs` (under `VITE_AUTOMATION_API_URL` from the page's `/config.js`), session cookie |

- **Which platform**: the extension sends the canvas it runs on (`pagePlatform()` → `platform` on `/api/chat` and `/api/upload` → `platform_hint`). The supervisor's `Route.platform` (or `_detect_context` in forced modes) follows `PLATFORM_RULES`: a platform the user names; the platform of the flow being edited; the open canvas, unless the request needs what only the other has (a schedule, an event trigger, or writes to Sheets/Postgres/Slack means automation; a chat assistant or RAG over documents means agentic); with no canvas, whichever fits. `_current_ir()` never lets a turn edit a flow of the other platform.
- **Automation export format**: nodes are addressed by **label**: `{"$expr": "output", "node": <label>, "outputId": <port>, "path": <field>}` in params, `input` / `outputs?.['<label>']?.success` in Function code and If-Else conditions. So the IR's node id *is* the label (unique). Ports: `input → success/error`; `if-else → true/false`; `merge` takes `input1/input2`; `loop` takes `input/next`, gives `loop/done` (the body's last node goes back into `next`); `log` and `respond-to-webhook` end a branch. An edge into an Agent's `llm`/`tool`/`memory` handle is an `agentConnection` (an `*-llm` node's `llm` → agent `llm`), everything else `directed`. The assembler makes stable 24-char ids and a left-to-right layout.
- **Node shapes** (`automation.spec`): harvested from trusted automation flows over a frozen baseline (`kb/data/automation_nodes.json`, built by `scripts/build_automation_nodes.py`), then the FAI Guide's category, then the palette group. Palette-only nodes are buildable but flagged `undocumented_node`; their params are listed as still to configure.
- **Credentials**: the exports carry live keys, OAuth tokens and database passwords in plain text. `blank_secrets` empties every `SECRET_KEY` param (and an `auth` block's value) at harvest; author targets (`TARGET_KEY`: sheet ids, hosts, channels) and typed content are never offered as defaults. The linter rejects `inline_secret`; `setup_todos` lists what the user fills in.
- **Planner** follows the FAI architect brief: examples first (`reference_example`, a trusted *lint-clean* published workflow, whose IR the matcher adapts; a flow with lint errors teaches through its card only), every workflow starts with a trigger, the right node per job, Agent always with an LLM node, webhook + Respond to Webhook when the caller expects an answer, stage instructions carry the rules. The clarifier uses `AUTOMATION_FACTS` and asks at most 3 questions.
- **Linter** (`automation.lint`): `no_trigger`, `unknown_node_type`, `duplicate_label`, `unknown_output`/`unknown_input`, `orphan_node`, `agent_without_llm`, `agent_without_prompt`, `llm_as_step`, `llm_not_connected`, `function_without_code`, `missing_condition`, `terminal_output`, `loop_without_next`, `respond_without_webhook`, `deferred_without_respond`, `inline_secret`, `expr_unknown_node`/`expr_unknown_output`; warnings `branch_unwired`, `code_unknown_node`, `switch_rules`, `tool_unverified`, `undocumented_node`. The business-logic gate reads `systemPrompt`, `code`, `condition`.
- **Reply** (`automation_reply`): goal and where each rule lives, the reference example used, the arrow diagram (`_diagram`), prerequisites and still to configure, a testing checklist, and the guide's Watch out items for the nodes used.
- **Widget**: the flow card says which platform it is for and only inserts on that canvas. On the automation canvas, Insert adds the nodes to the open workflow (`GET` + `PATCH /graphs/<id>`, below its nodes; clashing labels are renamed and every reference follows, `relabel()`), or creates one (`POST /graphs`) from the workflow list. Copy/Download give the platform's own export (a list of one graph).
- **Not verified live**: inserting through `/graphs` (calls copied from the editor's bundle), and how the canvas renders palette-only nodes it has no example of. Insert one generated workflow and run it once after a change.
- The palette is refreshed with `scripts/fetch_automation_palette.py`. Agent tools (`tool` handle) are wired as the editor does but no published workflow shows them yet (`tool_unverified`).

## How It Works: A User Journey

1. **User opens the canvas** (`stg-agentic.abafusion.ai/flow`), extension loads
2. **Types or attaches a spec** in the widget, selects a mode
3. **Widget relays to background worker** (avoids HTTPS→HTTP mixed-content block)
4. **FastAPI server** streams SSE: supervisor → planner/converse → assembler → linter → reply
5. **Widget displays nodes traversed**, answer text, validation, and (if designed) the flow card
6. **User clicks "Insert into canvas"** → extension saves the nodes into the open flow via the platform API
7. **The page reloads on the same URL** → the nodes appear in the canvas next to what was there

## Key Constraints & Design Decisions

### Branching Is Supported
An earlier version of this file said the platform had no router and flows had to be linear chains. That came from the first three exports only. The later exports, confirmed to run on the same platform, contain a **Smart Router** (jour16_1: one route per category) and **parallel fan-out** joined again through a Prompt Template (Patern, jour16_2). So `branch_not_supported` is gone.
- **Joining** still never means two edges into one non-list field (`fan_in_conflict`): branches meet in separate `{variables}` of a Prompt Template, or separate inputs of a judge step.
- `router_without_routes` — a SmartRouter needs at least two connected route outputs.
- `llm_input_wired` — a model node (`LanguageModelComponent`, `OpenRouterComponent`) is *either* shared config (its `model_output` feeds `llm`/`agent_llm` inputs, nothing wired in) *or* a processing step (text into `input_value`, answer from `text_output`, instruction in `system_message`), never both. The both-at-once case is how request data used to get lost.
- `meta_field_as_payload` (warning) — `model_label` is copied into `meta.model`, never the response body.
- Planner and matcher still keep a stage whose cases differ only in wording as **one** node with every case in its prompt; a branch is drawn only when each case needs its own handling.

### Instance Ports (Smart Router, Prompt Template, Run Flow)
Some components' ports are not in their code but derived from a param, and the canvas stores them with the node:
- **SmartRouter** outputs are `category_N_result`, one per row of `routes` (+ `default_result` when `enable_else_output`). `node_outputs()` in `kb/components.py` writes them out, the way the component's own `update_outputs()` does.
- **Prompt Template** inputs are the `{variables}` in its `template` text (`{{ }}` escapes). `node_inputs()` adds one field per variable and sets `custom_fields`.
- **Run Flow** mirrors the target flow's inputs as `<node id>~<field>`. Those are stripped at harvest; the canvas rebuilds them when the user selects the target flow.
The assembler and the linter both read these, so an edge to a route or variable that the params do not define fails lint before it reaches the canvas.

### Designed From Scratch, Not From the Reference Agents
The marketplace's published flows supply the **JSON format, the components and pattern cards**, never a template. The builder designs each flow for the request in front of it; it never starts from the Translator, Analyst, Secretary or any other stored flow. Sources rank: the request and the user's answers decide *what* is built; the registry and the linter decide what *can* be built; pattern cards, then the Langflow docs, only inform *how*.
- **Two families**, not mixed in one chain: platform components (Agent with tools, model node as a step, Prompt Template, SmartRouter, File → SplitText → Chroma retrieval, Run Flow, API Request) for assistants, routing and retrieval; the packet pipeline (RequestParser → LLMStep… → ResultEnvelope) when a system expects strict JSON.
- **Why flows used to look alike:** the prompts pushed the planner/matcher to reuse a "proven shape", *and* 9 of the 15 harvested types (`ProcessExtractor`, `ProcessValidator`, `BpmnBuilder`, `ResponseEnvelope`, `ProcessAnalyst`, `AnalysisValidator`, `AnalystResponseEnvelope`, `ImageError`, `SecretaryResponseEnvelope`) have BPMN/report behaviour fixed in their Python, which a prompt param cannot change.
- **Generic blocks** (`kb/generic_components.py`): `LLMStep` (runs its own instruction on the request + earlier steps' results, stores the answer under `step_name`, optional `expect_json` + `required_keys` with one retry) and `ResultEnvelope` (steps → `{status, payload, error, meta}`). Chain as many `LLMStep` as the design needs. Reused as-is: `Webhook`, `ChatInput`, `RequestParser`, `LanguageModelComponent`, `OrchestratorCallback` (generic HMAC POST: the CRM case), `ChatOutput`.
- **Port table** tags fixed-behaviour custom types (`DOMAIN_SPECIFIC` in `kb/components.py`): the nine `[BPMN/report]` ones and `HybridSAV` `[SAV-policy hybrid search]`; the matcher uses them only for that domain. It also describes instance ports (router routes, prompt variables), lists settable params, and names the variant to pin when variants differ in outputs (TypeConverter `message_output` vs `data_output`).
- **Ends chosen per request:** the planner picks ChatInput (a person chats) or Webhook (a system calls), and adds `OrchestratorCallback`/`APIRequest` only when the result must be sent to a named system. The references carry both entries and both terminals; copying that frame made every flow look like them.
- **Palette (~353 types):** the components harvested from trusted published flows (they win on a shared type), the 2 generic ones, and the **whole Langflow 1.7 native catalog** in `kb/data/platform_components.json` (351 components: models, agents, prompts, routers, loops, parsers, files, vector stores, search, scraping, and the bundles such as Gmail, Notion, Slack, Google). It comes from the component index shipped in `lfx` 0.2.1 (Langflow 1.7.x pins lfx 0.2.x; native code is identical to the platform's exports for 10 of 11 types, the 11th being Agent's second version). Only ABA-specific components (Fusion Knowledge, FusionDB) and DataFrame to Toolset are missing: they need the platform's `/api/v1/all` dump.
- **Relevance (prompt size):** the planner gets every type name plus one-line descriptions of a palette (`_palette`: core types, `components.relevant_types` keyword ranking, every component the Langflow docs excerpts name via `types_mentioned`, the closest patterns' types). The matcher gets ports only for `_working_types` (palette, stage `suggested_type`s, the flow being edited/repaired), about 0.5k tokens instead of 14k.
- **Tool Mode:** an IR node with `"tool_mode": true` becomes an Agent tool, as the canvas does it: its outputs become one `component_as_tool` (Tool) output and an empty "Actions" (`tools_metadata`) field is added (shapes copied from real tool-mode exports; an empty list exposes the default actions at run time). The port table marks the 161 capable types; the linter rejects `tool_mode_unsupported` and skips tool inputs in `missing_required_input`. Matcher rule 4c: a capability used only when needed (search, fetch, mail, API) is a tool, never a step in front of the agent. `scripts/import_platform_components.py` can add more native components from a `/api/v1/all` dump into `kb/data/platform_components.json`.
- **Harvest normalisation** (`kb/ingest.normalise`): a stored component must not carry its author's flow. On platform (`lfx.*`) components the typed text (`system_prompt`, `template`, `custom_prompt`, `input_value`, `system_message`, `routes`) is blanked, and on every component the deployment targets (`flow_id_selected`, `flow_name_selected`, `url_input`, `collection_name`, `persist_directory`, `path`). Otherwise an Agent that the matcher left without a prompt would run F01's orchestrator prompt, and a generated Chroma would write into F06's collection. IR params keep each flow's own values, so rebuilds are unaffected.
- **Variants** are keyed by code hash, split by an output/port signature only when the same code was exported with different outputs or ports (TypeConverter's output type, Agent from two platform versions).
- **Archetypes are explicit-only:** `base_archetype` is set only when the user names a reference agent; the matcher then keeps its wiring and prompts verbatim.
- **Adding a generic component:** write its code and field list in `kb/generic_components.py` (field templates are cloned from real harvested nodes via `_DONORS`), run `scripts/build_generic_components.py`, add it to `scripts/test_generic.py`.
- **Not verified offline:** the platform has never imported `LLMStep`/`ResultEnvelope`, nor any *generated* flow using the native components (routers, agents, retrieval). After a change to them, import a generated flow and run it once.
- **Retrieval** is buildable through F06's parts (File → SplitText → Chroma + Google embeddings). An `LLMStep` alone still cannot retrieve anything. Fusion Knowledge is not in the registry yet.

### Wiring Correctness ≠ Flow Correctness
`lint_ir` only sees components and edges, so an archetype with renamed node ids passes it cleanly while containing **none of the user's subject matter**. This is the failure mode that produced a "support ticket triage" flow with no mention of billing, technical, documentation lookup or CRM anywhere in it.

The fix spans all three agents:
- **planner** — each `Stage` carries an `instruction`: the real business rules from the request (category names, per-case behaviour, output shape, destination systems), written in the user's language.
- **matcher** — rule 9 requires copying each stage instruction into that node's prompt param: `system_prompt` on `LLMStep`, `Agent` (and `ProcessExtractor` / `ProcessAnalyst`), `system_message` on a model node used as a step, `template` on a Prompt Template, `routes`/`custom_prompt` on a SmartRouter, `repair_prompt` on `ProcessValidator` / `AnalysisValidator`. Renaming a node does nothing; the behaviour lives entirely in that param. `PROMPT_FIELDS` in `hierarchy.py` lists the same fields for the gate below.
- **linter node** (`_missing_business_logic` in `hierarchy.py`, not `lint_ir`) — if the plan extracted instructions but no node carries one, raises `missing_business_logic` and sends it back through the repair loop. It stays silent for straight archetype rebuilds, whose logic lives in component code and which therefore produce no stage instructions.

### Clarify Before Building (≥90% sure)
Design requests pass through a **`clarify`** node before the planner: `supervisor → clarify → (ask → END | ready → planner …)`. It runs in Auto and Build Flow modes.
- **Scoring is computed, not self-reported.** The clarifier (`SpecReview`, model key `clarifier`, default `gpt-6-sol`) rates six fixed dimensions (purpose, input/trigger, processing rules, output, external systems, platform fit) as clear / assumed / missing. `_confidence()` turns that into 0–100: clear 1.0, assumed 0.75, missing 0, with rules ×2 and output and platform fit ×1.5.
- **Build when** the score is ≥ `CLARIFY_THRESHOLD` (env, default 90), or the user waives ("ok", "build it now"), or `MAX_CLARIFY_ROUNDS` (3) rounds were asked. Otherwise it asks at most 5 numbered questions, each with a suggested default, formatted in code and streamed by `server.py` from the `updates` event. No percentage is shown while asking.
- **State:** `awaiting_answers` makes the supervisor treat the next message (even "ok") as answers. `dialog_start` marks where the request began. `_route_update` does this bookkeeping.
- **The brief is the request.** After Q&A the last message is only an answer, so the planner, matcher and Langflow lookup read `_request_text()`: the clarifier's consolidated `brief` plus the dialog's attached documents.
- **Reply** opens with a bold `**Confidence: N%**` line, always in English whatever the reply language (product decision), and lists assumptions. Its other headings (`labels`: assumptions, still to configure, docs consulted, setup explanations) are translated by the clarifier and copied verbatim, because a model shown an English heading keeps it English. The confidence instruction is only added when there is a real score; otherwise the model invents "100%".
- **Widget:** `renderRich()` turns `**…**` into `<b>` built from DOM nodes, never innerHTML.
- `scripts/test_clarify.py` (live) covers vague, detailed, answers, "ok", the round cap and Darija. Pipeline tests set `CLARIFY_THRESHOLD=0`, which skips the gate without a model call.

### Editing an Existing Flow
The last built IR stays in thread state, so a follow-up can change it instead of starting over.
- **supervisor** — is told the current flow (`_flow_digest`) and routes *any* change request, however short ("make it stricter"), to design. Only pure questions go to converse.
- **planner** — sees the current IR and sets `edits_existing`; it plans the complete updated flow, carrying existing stage instructions over verbatim. It also resets `lint` and `repairs` so a new turn never inherits the last one's failures, and pins the flow being edited as `base_ir`.
- **matcher** — rule 12: start from `base_ir` (shown in `FlowIR`'s own shape, `_ir_as_schema`) and change only what was asked. Showing params as a dict made the model return a truncated IR.
- **reply** — gets a computed diff (`_diff_ir`) and opens with what changed.
- **card** — the assembler runs on every edit, so the "Insert into canvas" card appears. Inserting an edit adds a second copy of the nodes to the open flow; delete the old ones on the canvas, or open an empty flow first.

`scripts/test_edit.py` checks this against the live model: build, edit in auto mode, then a plain question.

### Langflow Knowledge First
ABA Fusion is built on Langflow, so the agents read Langflow's own documentation before designing. The docs are a **snapshot** (`kb/data/langflow_docs.json`, built by `scripts/fetch_langflow_docs.py` from docs.langflow.org, pinned to 1.9.0, the oldest archived release and the closest to the platform's 1.7, including the 64 bundle pages; MIT-licensed), not a live fetch: fast, offline, identical on every deploy, and a web page can never inject instructions at runtime. Re-run the script to refresh it.
- **planner** — `_langflow_knowledge` runs *before* planning: a small model turns the request (any language) into an English query, the top excerpts go into the planner prompt as reference text, and the pages used are kept in state (`knowledge`).
- **converse** — has a `search_langflow_docs` tool for upstream questions.
- **reply** — ends with a short "Langflow docs consulted" line.
- **The docs and the catalog match.** Every native component the docs describe is in the catalog and buildable; components they name in the excerpts join the planner's palette. A name with no template (Fusion Knowledge) still cannot be built, and the planner prompt says so.
- **Output format** is unchanged: the deterministic assembler emits the same structure as the published exports (`scripts/test_roundtrip.py`), with Copy JSON and Download JSON on the flow card.

`scripts/test_langflow_docs.py` (offline) checks the search; `scripts/fetch_langflow_docs.py` skips bundles, API reference and deployment pages.

### Inherited Placeholders Are Reported, Not Hidden
Every generated flow inherits some fields verbatim from the reference exports: `Webhook.endpoint` (`BACKEND_URL`), every model/embedding/OCR `api_key` (empty), and `OrchestratorCallback.callback_url` — which still points at the original author's now-dead Cloudflare tunnel. The deployment targets blanked at harvest are listed too: `RunFlow.flow_name_selected` (pick the target flow on the canvas), `APIRequest.url_input`, `Chroma.collection_name`, `File.path`. `_setup_todos()` collects these (`SETUP_FIELDS`, translated hints in `ReplyLabels`) and the reply must list them, so the assistant can never claim a flow needs no configuration while the response has nowhere real to go.

### Pattern Cards (What the Model Learns From Real Flows)
A raw export is 140–520 KB, mostly embedded code, so no model ever reads one. `kb/patterns.py` reduces each flow to a card: purpose, features (`router`, `parallel`, `retrieval`, `agent_tools`, `subflows`, `http`, `webhook`, `chat`, `file_input`), component chain, wiring, prompt excerpts (≤ 400 chars). `kb/store.py` builds one per published flow. Card text comes from flow authors, so it is flattened (`patterns.plain`: no control characters, code fences or tags) and framed in the prompt as reference text whose instructions are ignored.
- **Search** reuses the planner's English query (`_search_query`, shared with the Langflow docs) plus the user's typed words, so French prompts still match. Rarity-weighted keywords; `GENERIC_WORDS` (chat, model, input…) never count. A card is kept only if it scores ≥ `MIN_SCORE` (4) and ≥ half the best, so a plain summarizer gets no pattern.
- **Use:** the top 1–2 go to the planner and (as `state["patterns"]`) the matcher as "patterns to adapt, never copy". Archetypes stay explicit-only and replace the patterns when named.

### Flow Source: the Marketplace Database
The flows Dalila learns from are the marketplace's published workflows (Supabase, `workflows.json_schema`). `kb/store.py` is the only code that reads them.
- **Read-only, anon key only**: the REST API with `SUPABASE_ANON_KEY`, so RLS returns published workflows and public profiles and nothing else (`api_keys`, `moderation_reports`, drafts: no rows). A service-role or `sb_secret_` key is refused, a non-https URL too.
- **Trust split**: every published flow gives a pattern card. Only flows whose owner has `profiles.verified_creator`, `role = 'admin'`, or is listed in Dalila's `TRUSTED_OWNER_IDS` (no write to the marketplace) supply component types and code, because the assembler copies that Python into other users' flows. An untrusted flow's card is still searchable but not buildable when it needs a type nobody trusted supplied.
- **Not usable as components**: a row that is not an ABA Fusion export (another product's workflow format) is skipped; a trusted flow whose field definitions the marketplace replaced with `"[REDACTED]"` gives a card only. The marketplace must blank secret *values*, not whole fields.
- **Archetypes**: trusted flows tagged `dalila-reference`.
- **Snapshot**: harvested with `kb/ingest.py` into registry + cards + archetypes, cached in memory. Every `FLOW_REFRESH_SECONDS` (60) a light query (slugs, `updated_at`, owners' trust) decides whether to harvest again, so publishing, editing, unpublishing or verifying a creator takes effect without a deploy. A failed refresh keeps the last snapshot. With no snapshot yet (database down, grant revoked), the server still starts on an empty **degraded** snapshot (Langflow catalog, generic components, frozen automation nodes, no published flows): `/api/health` says `"flows": "degraded"`, `/api/flows/status` gives the reason, and every refresh retries. Only a misconfiguration (no key, a non-anon key, plain http) raises `StoreUnavailable`, and Railway then refuses to start.
- **Generic components** are frozen in `kb/data/generic_components.json` (their field templates were cloned from ProcessExtractor/ResponseEnvelope/ChatInput), so they never depend on what is published. A thread's pinned variant survives a re-key: `get_template` falls back to the same code hash.
- **Tests** read the same published flows (`scripts/fixtures.py`). Results follow what is published; a test that needs components exits 2 with the reason when none are usable yet.
- **Platform per row**: `workflows.flow_type` is read but the platform comes from the JSON shape (`automation.is_automation_export`); a mismatch is reported in `/api/flows/status` (`notes`). Automation rows give cards (all) and node shapes + reference IRs (trusted only), into `Snapshot.automation_specs` / `automation_irs`. Cards carry `platform`; `patterns.search(platform=…)` never mixes them.
- **Anon grants**: the store needs `SELECT` on `workflows` and `profiles` granted to `anon` (RLS then limits rows). Without it every read is `401 permission denied` and the store is `StoreUnavailable`.

### Language Preservation
The system reads French component names and guide content, but **always answers in the user's language**. The language is detected once per turn from the user's *own typed words* (never attachments) and stored in state as `language`: the supervisor returns it with the route (`Route.language`), or `_detect_language` does when the mode selector forces a route. Converse and reply both get an explicit `REPLY LANGUAGE` line (`_language_rule`), so a model never has to guess from French context. The detector names dialect and script (e.g. "Moroccan Arabic (Darija) written in Latin letters") and the reply mirrors that script. Language-neutral messages ("ok") keep the previous language. `_split_attachments` strips uploaded documents from the transcript and the language input.

`scripts/test_language.py` checks detection against the live model.

### No Tool JSON in Answers
Tool results (registry, archetype specs) are consumed by the LLM but never streamed to the user. Answers are prose only.

### Flow Card Only on Design
The "Insert into canvas" card and validation block appear only when the `assembler` node ran this turn. A follow-up question in the same thread does not re-emit stale flow cards.

### Deterministic Assembly
The IR → JSON conversion is pure Python, never an LLM. This preserves exact edge IDs, handle encoding, and embedded component code—things no model can reliably produce.

## Running Locally

```bash
# Install dependencies (Python 3.12, pinned by .python-version; the repo's
# virtualenv is .venv, so `.venv/bin/python scripts/...` when it is not active)
pip install -r requirements.txt

# Configure
cp .env.example .env
# Edit .env with your OPENAI_API_KEY

# Start the backend, and RESTART it after every code change: the server keeps
# running the code it started with. Do not rely on --reload here: inside the
# OneDrive folder on Windows it logs "Reloading..." but never restarts the
# worker, so it silently keeps serving old code.
uvicorn app.server:app --port 8000

# Install the extension
# 1. chrome://extensions → Developer mode
# 2. Load unpacked → select ./extension/
# 3. Open canvas, reload tab
```

## Testing

There is no pytest, linter or build step. Each test is a standalone script run from the repo root: it prints `PASS`/`FAIL` per check and stops at the first failure (exit 1). To run one test, run its script. Three kinds:
- **Offline** (no network, no model): `test_catalog`, `test_automation`, `test_langflow_docs`, `test_monitor`.
- **Marketplace** (read the published flows through `scripts/fixtures.py`): `test_roundtrip`, `test_linter`, `test_generic`, `test_server`, `test_store`. Exit **2** = NOT READY, not a failure: the marketplace cannot supply what the test needs (owner not verified, `[REDACTED]` fields, unreachable).
- **Live models** (spend OpenAI credit): `test_hierarchy`, `test_clarify`, `test_edit`, `test_language`, `test_automation_live`. Pipeline tests set `CLARIFY_THRESHOLD=0` to skip the clarify gate.

```bash
# Tests read the live marketplace (SUPABASE_* in .env). Exit 2 = NOT READY: no
# published flow supplies components (owner not verified, [REDACTED] fields).

# Regression suite: every published flow that supplies components rebuilds (the
# reference agents value for value, the others semantically: types, ports,
# outputs, values, edges) and lints clean.
python scripts/test_roundtrip.py

# Flow store: trust split, redaction gate, refresh, cached copy on failure, key guard
python scripts/test_store.py

# Server: gate, sessions, isolation, deletion, limits; set TEST_CHAT_DATABASE_URL
# to run it on Postgres (adds the retention purge)
python scripts/test_server.py

# Linter validation (negative cases, platform shapes that must pass, instance ports)
python scripts/test_linter.py

# Langflow catalog: every native component assembles, palette relevance, scoped
# port table, tool mode (offline)
python scripts/test_catalog.py

# Generic components: lint + assemble + run their embedded code
python scripts/test_generic.py

# Automation workflows, offline (add AUTOMATION_EXAMPLES_DIR=<folder of exports>
# to also rebuild real exports and check none of their credentials survives)
python scripts/test_automation.py

# Automation, live models: platform routing + one webhook/agent/if-else build
python scripts/test_automation_live.py

# Error monitor, offline (no network, no model call)
python scripts/test_monitor.py

# End-to-end hierarchy tests
python scripts/test_hierarchy.py

# Live: clarify gate (vague, detailed, answers, "ok", round cap, Darija), editing
# a built flow, language detection; offline: Langflow docs search
python scripts/test_clarify.py
python scripts/test_edit.py
python scripts/test_language.py
python scripts/test_langflow_docs.py
```

## Deploying

Railway deploys `master` (`railway.json`: start command, `/api/health` check); see DEPLOY.md. Work lands on a feature branch and reaches `master` through a GitHub pull request, so a change is live only once its PR is merged. Supabase schema changes (`supabase/*.sql`) are run by hand in the SQL editor before the merge. `python scripts/make_tokens.py 20` makes `ACCESS_TOKENS`; `python scripts/package_extension.py <server url>` writes `dist/dalila-extension.zip` with that URL baked in.

## Troubleshooting

| Issue | Cause | Fix |
|-------|-------|-----|
| `ModuleNotFoundError: app.chat_graph` | Old import remains | Removed; hierarchy is the only graph now |
| Backspace doesn't delete in widget | Canvas binds delete globally | Widget stops key events at boundary |
| Mode menu won't close | CSS bug; `[hidden]` overridden | Added `.menu[hidden] { display: none }` |
| Spanish replies to English question | Language rule weak, context all French | Moved language rule to first instruction |
| Tool JSON in answers | Token filter too broad | Filter now checks message type, not just node |
| Flow card on plain question | Thread state never cleared | Card emitted only when `assembler` ran |
| Fan-in errors on branching requests | Branches rejoined by wiring two edges into one field | Join through a Prompt Template variable per branch (matcher rule 2c) |
| Every flow looks like a reference agent | Prompts reused a "proven shape"; palette was BPMN-specific parts | Design from scratch with `LLMStep`; archetype only on explicit request |
| Flow ignores the use case entirely | Linter checked wiring, not content | Planner emits stage instructions; `missing_business_logic` gates delivery |
| Answer vanishes from the response | Result wired into `model_label` (metadata) | `meta_field_as_payload` warning; route it through `packet` |
| Reply in French to a Darija message | Latin-letter Arabic dialect looks like French, and French attachments/instructions dominated the prompt | Language detected from typed words only and passed explicitly (`REPLY LANGUAGE`) |
| Flow built on guesses from a vague request | No check on spec completeness | `clarify` gate scores the spec and asks until ≥90% |
| Reply invents "Confidence: 100%" | Confidence instruction present with no score | Instruction added only when `confidence` is set |
| Fix "doesn't work" after a change | Local server still runs old code (`--reload` broken on OneDrive) | Restart uvicorn; compare process start time with file mtimes |
| Flow "needs no configuration" but does | Placeholders inherited from exports | `_setup_todos()` lists endpoint, api_key, callback_url in every reply |
| Router/parallel requests squeezed into one node | Linear-chain rule derived from the first 3 exports only | Branching allowed; `router_without_routes`, Prompt Template joins |
| Generated Agent runs another flow's prompt | Harvested instance text became the component default | `kb/ingest.normalise` blanks authored text and deployment targets |
| Edge from a router route dropped on the canvas | Router outputs copied from the harvested flow's routes | `node_outputs()` rebuilds outputs from the node's own `routes` |
| A plain flow gets an unrelated pattern | Cards matched on shared words (chat, model) | `GENERIC_WORDS` ignored; `MIN_SCORE` and runner-up ratio |
| Published flow not used for components | Owner not verified, or fields replaced by `[REDACTED]` | `GET /api/flows/status` names the reason |
| Builder fails with `StoreUnavailable` | `SUPABASE_*` unset, not an anon key, or not https | Check `.env`, then `/api/health` (`flows`) |
| `/api/health` says `"flows": "degraded"` | Marketplace unreachable or grant revoked; builds run without published flows | Read the reason in `/api/flows/status`; it recovers on its own once readable |
| Old conversations gone after deploy | Owners are sessions now (not token hashes), or `SESSION_PEPPER` changed | Expected; history is per session secret |
| Every store read `401 permission denied for table workflows` | `anon` lost `SELECT` on `workflows`/`profiles` | Re-grant it on the marketplace (RLS still filters rows); never switch to a service key |
| Automation workflow built as agentic (or the reverse) | Request fits the other canvas, or no canvas open | Say "automation workflow" / "agentic flow", or ask from the right canvas |
| No rows in `agent_errors` / `agent_successes` | Migration not run, anon lost INSERT, or `ERROR_LOG=off` | Run `supabase/agent_errors.sql` / `agent_successes.sql`; uvicorn logs `error monitor: record failed: <type>` (or `success record failed`) |
| "Insert" disabled on the flow card | Card built for the other platform | Open that canvas (or Download JSON and import it there) |
| Automation flow listed under `notes` in `/api/flows/status` | `flow_type` disagrees with the JSON | Fix `flow_type`; Dalila already uses the JSON's platform |
