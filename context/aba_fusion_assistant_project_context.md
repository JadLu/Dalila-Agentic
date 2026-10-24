# Project Context: ABA Fusion Flow Assistant

## 1. Project Overview
**Goal:** Build an AI-powered chatbot assistant to help users design, configure, and generate LangFlow/ReactFlow graphs for the ABA Fusion platform (stg-agentic.abafusion.ai).
**Delivery Mechanism:** A browser extension that injects a chat interface into the ABA Fusion platform page. The backend generates valid, platform-compliant JSON graphs that can be imported or directly injected into the ReactFlow canvas.

## 2. Tech Stack & Environment
*   **Core Frameworks:** Python, LangGraph (Stateful multi-agent orchestrator), LangChain.
*   **LLM Provider:** OpenAI (configured via `.env`).
*   **Backend Server:** FastAPI (planned for Phase 4 to bridge LangGraph and the browser extension).
*   **Target Output:** ReactFlow/LangFlow JSON format (specifically matching ABA Fusion's schema with `data.nodes` and `data.edges` using `xy-edge__` formats).
*   **Dev Environment:** Linux Mint, VS Code, Python Virtual Environment (`.venv`).

## 3. Architecture Pattern: Hierarchical Supervisor
Instead of a simple router or swarm, the agent relies on a **Hierarchical Supervisor** pattern to maintain flow state and delegate complex tasks:
1.  **Supervisor (Orchestrator):** Manages conversation state, interprets user intent, and delegates tasks.
2.  **Workflow Planner (Agent):** Deconstructs plain-English requests into pipeline stages (e.g., Input -> LLM -> Parser -> Output).
3.  **Component Specialist (Agent):** Matches planned steps against the platform's exact component catalog, handling input/output port types and parameters.
4.  **Graph Assembler & Linter (Code/Agent):** Assembles the JSON payload, applies grid coordinates for the visual canvas, and runs deterministic validation to prevent broken links.

## 4. Knowledge Retrieval Strategy
A monolithic Vector Database (RAG) is insufficient for strict JSON schema generation. The knowledge base is split into four tiers:
1.  **Component Schema Registry (Exact-Match Dict):** Structured metadata for the 8 native families (`Input & Output`, `Data Sources`, `Models & Agents`, `LLM Operations`, `Files`, `Processing`, `Flow Control`, `Utilities`) and external bundles. Defines required inputs, output types (`Message`, `Data`, `LanguageModel`), and parameters.
2.  **Flow Archetypes and Pattern Cards:** Real flow exports define the JSON format and supply components. Each is summarized as a pattern card (components, wiring, prompt style) that the planner reads as a pattern to adapt, never as a template: every flow is designed from scratch for its request. The three reference agents are rebuilt verbatim only when a user names one.
3.  **Documentation RAG (Vector Search):** Semantic search reserved *only* for high-level platform concepts and guides (from `guide_plateforme_agentic_ai.md`).
4.  **Deterministic Python Linter:** Hardcoded Python rules (using DFS/graph logic) to check for orphan nodes, infinite loops, and handle type mismatches before delivering the JSON.

## 5. Development Roadmap
We are building this iteratively in 4 distinct phases:

*   **Phase 1: Base Conversational Shell**
    *   Set up a single-node LangGraph conversational loop with `MemorySaver` in VS Code terminal to verify the environment, API keys, and basic streaming.
*   **Phase 2: Knowledge Base & Tool Layer**
    *   Build isolated Python modules: `components.py` (Registry), `archetypes.py` (Templates), and `doc_search.py` (Vector RAG).
    *   Wrap these as LangChain tools.
*   **Phase 3: Hierarchical Multi-Agent Graph**
    *   Implement the Supervisor, Planner, Matcher, and Assembler agents.
    *   Bind the Phase 2 tools to the specialized agents.
    *   Integrate the Python Linter node.
*   **Phase 4: API & Browser Extension Integration**
    *   Wrap the LangGraph workflow in a FastAPI/WebSocket endpoint.
    *   Build the Chrome/Firefox extension to send queries and receive validated JSON flow configurations.

## 6. Key Learnings from Reference Files
*   **Custom Node Pattern:** The three reference agents (`Translator`, `Analyst`, `Secretary`) follow an asynchronous Webhook pattern: `Webhook (in)` -> `RequestParser` -> `LLM/Processing` -> `Validator` -> `ResponseEnvelope` -> `OrchestratorCallback`. It is one pattern among several, not the platform's shape: later exports use Agents with tools, Smart Routers, parallel branches joined by Prompt Templates, Run Flow sub-flows and retrieval (File -> SplitText -> Chroma).
*   **Node Strictness:** Nodes have strict UUIDs, specific `base_classes` (`Data`, `Message`, `LanguageModel`), and `xy-edge__` formatted edge IDs that must be generated flawlessly for the canvas to render them.
*   **LLM Shared Nodes:** Language Model nodes are often instantiated once and shared across multiple processing nodes using handle references (e.g., `LanguageModel-A1llm` connecting to multiple Extractors/Validators).