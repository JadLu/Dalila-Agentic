"""FastAPI bridge: SSE streaming endpoint plus a static test UI for Chrome."""

import json
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel

from app.config import MODEL_NAME
from app.files import extract_text

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Nodes whose tokens are meant for the user. Planner/matcher emit structured
# JSON, so streaming them would spray schema into the chat.
USER_FACING_NODES = {"respond", "converse", "reply"}

# Total budget for a single upload turn, across all attached files combined.
MAX_UPLOAD_CHARS = 150_000

DEFAULT_UPLOAD_INSTRUCTION = (
    "Use the attached specification/documentation to build the flow it "
    "describes. Match the platform's component types and wiring exactly — "
    "ask only if something essential is missing."
)

# "auto" lets the supervisor classify the turn itself (default). "simple"
# and "full" force it straight to converse or the planner/matcher/assembler
# chain, skipping classification — the user's manual override of the
# automatic routing.
MODE_TO_ROUTE = {"simple": "converse", "full": "design"}

app = FastAPI(title="ABA Fusion Flow Assistant")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# One checkpointer per process so thread_id keeps conversation history.
_checkpointer = MemorySaver()
_graphs: dict = {}


def get_graph():
    """Return the hierarchical flow graph (only one now)."""
    if "flow" not in _graphs:
        from app.agents.hierarchy import build_flow_graph

        _graphs["flow"] = build_flow_graph(checkpointer=_checkpointer)
    return _graphs["flow"]


class ChatRequest(BaseModel):
    message: str
    thread_id: str = "default"
    mode: str = "auto"  # "auto" | "simple" | "full"


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "model": MODEL_NAME}


async def _run_stream(graph, config: dict, content: str, forced_route: str | None = None):
    seen_node = None
    ran_nodes = set()
    try:
        async for mode, chunk in graph.astream(
            {"messages": [HumanMessage(content=content)], "forced_route": forced_route},
            config=config,
            stream_mode=["updates", "messages"],
        ):
            if mode == "updates":
                for node in chunk:
                    ran_nodes.add(node)
                    if node != seen_node:
                        seen_node = node
                        yield _sse({"type": "node", "name": node})
            elif mode == "messages":
                msg, meta = chunk
                text = getattr(msg, "content", "")
                # Only the assistant's own prose. The converse node's tool loop
                # also emits ToolMessages carrying raw registry JSON, and those
                # would otherwise be streamed to the user as if they were text.
                is_assistant = getattr(msg, "type", "") in ("ai", "AIMessageChunk")
                if text and is_assistant and meta.get("langgraph_node") in USER_FACING_NODES:
                    yield _sse({"type": "token", "content": text})

        # Thread state keeps the last built flow forever, so a plain question
        # asked after a build would otherwise re-emit that flow's card. Only a
        # turn that actually ran the design path may surface one.
        if "assembler" in ran_nodes:
            values = graph.get_state(config).values if graph.get_state(config) else {}
            if values.get("lint"):
                lint = values["lint"]
                yield _sse(
                    {
                        "type": "lint",
                        "ok": lint.get("ok", False),
                        "summary": lint.get("summary", ""),
                        "issues": lint.get("issues", []),
                    }
                )
            if values.get("flow_json"):
                yield _sse({"type": "flow_json", "payload": values["flow_json"]})
    except Exception as exc:  # surface errors in the UI instead of a dead stream
        yield _sse({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
    yield _sse({"type": "done"})


def _stream_response(
    graph, config: dict, content: str, forced_route: str | None = None
) -> StreamingResponse:
    return StreamingResponse(
        _run_stream(graph, config, content, forced_route),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/chat")
async def chat(req: ChatRequest):
    graph = get_graph()
    config = {"configurable": {"thread_id": req.thread_id}}
    return _stream_response(graph, config, req.message, MODE_TO_ROUTE.get(req.mode))


@app.post("/api/upload")
async def upload(
    thread_id: str = Form("default"),
    message: str = Form(""),
    mode: str = Form("auto"),
    files: list[UploadFile] = File(...),
):
    """Accept spec/documentation files and feed their text into the same
    hierarchical graph as a normal chat turn, so the supervisor can route it
    straight to the planner/matcher/assembler chain and produce flow JSON."""
    sections = []
    for upload_file in files:
        data = await upload_file.read()
        name = upload_file.filename or "file"
        try:
            text = extract_text(name, data)
        except ValueError as exc:
            text = f"[Could not read this file: {exc}]"
        sections.append(f"### File: {name}\n\n{text}")

    bundle = "\n\n".join(sections)
    if len(bundle) > MAX_UPLOAD_CHARS:
        bundle = bundle[:MAX_UPLOAD_CHARS] + "\n\n[...truncated...]"

    intro = message.strip() or DEFAULT_UPLOAD_INSTRUCTION
    content = f"{intro}\n\n{bundle}" if bundle else intro

    graph = get_graph()
    config = {"configurable": {"thread_id": thread_id}}
    return _stream_response(graph, config, content, MODE_TO_ROUTE.get(mode))
