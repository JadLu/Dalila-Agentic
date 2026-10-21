# Dalida AI — LangGraph Flow Assistant

## Overview

**Dalida AI** is a hierarchical multi-agent system built with LangGraph that designs ABA Fusion flows from chat or specification files. Users describe flows in natural language; the system builds validated platform JSON that can be inserted directly into the canvas via a browser extension.

## Project Structure

```
LangGraph/
├── app/                    # FastAPI backend + LangGraph agents
│   ├── agents/
│   │   └── hierarchy.py    # 8-node supervisor graph (design route)
│   ├── config.py           # OpenAI API keys, model selection
│   ├── files.py            # PDF/DOCX/text extraction
│   ├── server.py           # SSE streaming, /api/chat, /api/upload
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
│   ├── components.py       # Registry lookup & port table
│   ├── archetypes.py       # 3 reference flow templates
│   ├── doc_search.py       # French platform guide search
│   ├── linter.py           # 14 validation rules
│   ├── assembler.py        # Deterministic IR → platform JSON
│   ├── tools.py            # 8 LangChain tools bound to converse agent
│   └── data/
│       ├── registry.json   # 15 component types + 3 variants each
│       └── archetypes.json # Translator, Analyst, Secretary flows
│
├── scripts/
│   ├── extract_schema.py   # Harvest registry/archetypes from context/
│   ├── test_roundtrip.py   # Verify byte-faithful rebuilds
│   ├── test_linter.py      # Negative tests for the validation rules
│   └── test_hierarchy.py   # End-to-end agent tests
│
└── context/                # Reference flows & documentation
    ├── Agent 1 - Translator.json
    ├── Agent 2 - Analyst.json
    ├── Agent 3 - Secretary.json
    ├── aba_fusion_assistant_project_context.md
    ├── guide_plateforme_agentic_ai.md  # French platform guide
    └── RoadMap
```

## Why Two Folders: `app/` vs. `context/`

- **`app/`** — The **running system**: FastAPI server, LangGraph agents, knowledge base. This is what executes when you start uvicorn.
- **`context/`** — **Reference data**: harvested from three real ABA Fusion flows (the archetypes), plus documentation. It never runs; it's read once by `scripts/extract_schema.py` to populate the registry and archetypes, and by the doc search tool at runtime.

## Configuration

### Environment (`.env`)
```
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o  # Default; override here
```

### FastAPI Server (`app/server.py`)
- Listens on `http://127.0.0.1:8000`
- Two POST endpoints:
  - `/api/chat` — plain text + mode (auto/simple/full)
  - `/api/upload` — multipart form with files + mode
- SSE streaming: `supervisor → converse/planner → assembler → linter → reply`
- `GET /api/history?thread_id=...` — replays a thread's chat text so the widget can restore it after a reload
- **Auth**: `ACCESS_TOKENS` (comma-separated) enables `Authorization: Bearer <token>` on chat/upload/history. Empty = open, for local dev. `/api/health` stays open.
- **Sessions**: threads persist in SQLite (`CHECKPOINT_DB`, default `data/checkpoints.db`; a mounted volume in production). Each thread id is namespaced by a hash of the caller's token, so users can't read each other's threads. The extension keeps its thread id in `chrome.storage.local`, so a refresh (including the one after "Insert into canvas") resumes the same conversation. Flow cards are not replayed, only the chat text.
- **Deploy**: single instance (SQLite volume); `railway.json` holds the start command and health check.

### LangGraph Hierarchy (`app/agents/hierarchy.py`)
Eight nodes orchestrate the design pipeline:
1. **supervisor** — Routes to converse or design based on the request (or forced mode)
2. **converse** — Q&A with KB tools (lookup, archetypes, doc search)
3. **planner** — Stages the flow; suggests a base archetype
4. **matcher** — Generates component IR (nodes + edges)
5. **assembler** — Deterministic IR → platform JSON
6. **linter** — Validates (14 rules: empty flow, orphan nodes, type mismatch, fan-in, branching, etc.) plus the business-logic gate below
7. **repair** — Increments counter; loops back to matcher on lint failure (max 2 repairs)
8. **reply** — Summarizes the built flow in the user's language

### Knowledge Base (`kb/`)
Four tiers of lookup, all called by the converse agent's tools:

| Tier | File | Purpose | Speed |
|------|------|---------|-------|
| 1 | `components.py` | Registry: exact-match component types, variants, ports | ~0ms |
| 2 | `archetypes.py` | 3 proven templates (Translator, Analyst, Secretary) | ~0ms |
| 3 | `doc_search.py` | Semantic search over the French platform guide | ~100ms |
| 4 | `linter.py` | Validation rules, no lookup | ~1ms |

**Assembler** (`kb/assembler.py`): Takes IR (nodes + logical edges) and produces the exact platform JSON, byte-faithful to the original exports. Handles:
- Edge ID encoding (replaces `"` with U+0153, platform quirk)
- Canvas layering (longest-path layout for left-to-right rendering)
- Custom component code preservation (up to 74KB embedded Python)

### Browser Extension (`extension/`)
Injects a floating widget into the ABA Fusion canvas page (`https://*.abafusion.ai/*`):
- **Launcher bubble** — bottom-right, toggles the panel open/closed
- **Mode selector** — Auto / Simple Q&A / Build Flow
- **File attachment** — `.txt`, `.md`, `.json`, `.pdf`, `.docx` up to 5MB each
- **Insert to canvas** — calls `POST /api/v1/flows/` using your logged-in session
- **Settings** — server URL, platform API key (optional)

## How It Works: A User Journey

1. **User opens the canvas** (`stg-agentic.abafusion.ai/flow`), extension loads
2. **Types or attaches a spec** in the widget, selects a mode
3. **Widget relays to background worker** (avoids HTTPS→HTTP mixed-content block)
4. **FastAPI server** streams SSE: supervisor → planner/converse → assembler → linter → reply
5. **Widget displays nodes traversed**, answer text, validation, and (if designed) the flow card
6. **User clicks "Insert into canvas"** → extension creates the flow via platform API
7. **User refreshes** → flow appears in the canvas

## Key Constraints & Design Decisions

### No Branching
This platform has **no branch, router, condition, merge or join component**. Flows are always linear chains. Conditional logic goes inside a processing node's prompt, not as graph topology.

The linter enforces this structurally: any node feeding two different targets raises `branch_not_supported`. The one exception is the shared `LanguageModelComponent`, which legitimately fans out to every processor's `llm` input. Without this rule the matcher would draw the branch anyway and then fake the rejoin by abusing an unrelated downstream field — e.g. stuffing a second LLM's answer into `ResponseEnvelope.model_label`, which is free-text metadata and silently drops it from the response.

Two further rules guard the same area:
- `llm_input_wired` — nothing may wire *into* a `LanguageModelComponent`. It is a model-config node; request data flows through a processor's `packet` + `llm` pair.
- `meta_field_as_payload` (warning) — `model_label` is copied into `meta.model`, never the response body.

### Wiring Correctness ≠ Flow Correctness
`lint_ir` only sees components and edges, so an archetype with renamed node ids passes it cleanly while containing **none of the user's subject matter**. This is the failure mode that produced a "support ticket triage" flow with no mention of billing, technical, documentation lookup or CRM anywhere in it.

The fix spans all three agents:
- **planner** — each `Stage` carries an `instruction`: the real business rules from the request (category names, per-case behaviour, output shape, destination systems), written in the user's language.
- **matcher** — rule 9 requires copying each stage instruction into that node's prompt param: `system_prompt` on `ProcessExtractor` / `ProcessAnalyst`, `repair_prompt` on `ProcessValidator` / `AnalysisValidator`. Renaming a node does nothing; the behaviour lives entirely in that param.
- **linter node** (`_missing_business_logic` in `hierarchy.py`, not `lint_ir`) — if the plan extracted instructions but no node carries one, raises `missing_business_logic` and sends it back through the repair loop. It stays silent for straight archetype rebuilds, whose logic lives in component code and which therefore produce no stage instructions.

### Editing an Existing Flow
The last built IR stays in thread state, so a follow-up can change it instead of starting over.
- **supervisor** — is told the current flow (`_flow_digest`) and routes *any* change request, however short ("make it stricter"), to design. Only pure questions go to converse.
- **planner** — sees the current IR and sets `edits_existing`; it plans the complete updated flow, carrying existing stage instructions over verbatim. It also resets `lint` and `repairs` so a new turn never inherits the last one's failures, and pins the flow being edited as `base_ir`.
- **matcher** — rule 12: start from `base_ir` (shown in `FlowIR`'s own shape, `_ir_as_schema`) and change only what was asked. Showing params as a dict made the model return a truncated IR.
- **reply** — gets a computed diff (`_diff_ir`) and opens with what changed.
- **card** — the assembler runs on every edit, so the "Insert into canvas" card appears. An edit is inserted as a *new* flow (the platform call is a create); it is not an in-place update.

`scripts/test_edit.py` checks this against the live model: build, edit in auto mode, then a plain question.

### Inherited Placeholders Are Reported, Not Hidden
Every generated flow inherits some fields verbatim from the reference exports: `Webhook.endpoint` (`BACKEND_URL`), `LanguageModelComponent.api_key` (empty), and `OrchestratorCallback.callback_url` — which still points at the original author's now-dead Cloudflare tunnel. `_setup_todos()` collects these and the reply must list them, so the assistant can never claim a flow needs no configuration while the response has nowhere real to go.

### Language Preservation
The system reads French component names and guide content, but **always answers in the user's language**. The language rule is the first instruction in every LLM prompt.

### No Tool JSON in Answers
Tool results (registry, archetype specs) are consumed by the LLM but never streamed to the user. Answers are prose only.

### Flow Card Only on Design
The "Insert into canvas" card and validation block appear only when the `assembler` node ran this turn. A follow-up question in the same thread does not re-emit stale flow cards.

### Deterministic Assembly
The IR → JSON conversion is pure Python, never an LLM. This preserves exact edge IDs, handle encoding, and embedded component code—things no model can reliably produce.

## Running Locally

```bash
# Install dependencies
pip install -r requirements.txt

# Configure
cp .env.example .env
# Edit .env with your OPENAI_API_KEY

# Start the backend
uvicorn app.server:app --port 8000

# Install the extension
# 1. chrome://extensions → Developer mode
# 2. Load unpacked → select ./extension/
# 3. Open canvas, reload tab
```

## Testing

```bash
# Regression suite (ensures rebuilds match originals)
python scripts/test_roundtrip.py

# Linter validation (negative cases for the rules)
python scripts/test_linter.py

# End-to-end hierarchy tests
python scripts/test_hierarchy.py
```

## Troubleshooting

| Issue | Cause | Fix |
|-------|-------|-----|
| `ModuleNotFoundError: app.chat_graph` | Old import remains | Removed; hierarchy is the only graph now |
| Backspace doesn't delete in widget | Canvas binds delete globally | Widget stops key events at boundary |
| Mode menu won't close | CSS bug; `[hidden]` overridden | Added `.menu[hidden] { display: none }` |
| Spanish replies to English question | Language rule weak, context all French | Moved language rule to first instruction |
| Tool JSON in answers | Token filter too broad | Filter now checks message type, not just node |
| Flow card on plain question | Thread state never cleared | Card emitted only when `assembler` ran |
| Fan-in errors on branching requests | No merge component exists | Constraint now explicit; loops condition into node prompt |
| Flow ignores the use case entirely | Linter checked wiring, not content | Planner emits stage instructions; `missing_business_logic` gates delivery |
| Answer vanishes from the response | Result wired into `model_label` (metadata) | `meta_field_as_payload` warning; route it through `packet` |
| Flow "needs no configuration" but does | Placeholders inherited from exports | `_setup_todos()` lists endpoint, api_key, callback_url in every reply |

---

**Last updated:** October 21, 2026  
**Version:** 0.1.0 (Phase 3: Hierarchy + Phase 4: Extension)  
**Author:** Claude Haiku 4.5
