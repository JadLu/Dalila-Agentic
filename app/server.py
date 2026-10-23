"""FastAPI bridge: SSE streaming endpoint plus a static test UI for Chrome."""

import hashlib
import hmac
import json
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel

from app.config import (
    ACCESS_TOKENS,
    AGENT_MODELS,
    CHECKPOINT_DB,
    MODEL_NAME,
    ON_RAILWAY,
    PERSISTENT_STORAGE,
)

log = logging.getLogger("uvicorn.error")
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

THREAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Matches the per-file header that /api/upload prepends to each attachment.
FILE_HEADER_RE = re.compile(r"^### File: (.+)$", re.MULTILINE)

# One checkpointer per process, opened on startup. It persists every thread to
# SQLite, so a conversation survives page refreshes and server restarts.
_state: dict = {}
_graphs: dict = {}


# The checkpointer writes the whole state (messages plus the built flow, which can
# embed tens of KB of component code) after every graph step, so one build leaves
# ~8 checkpoints of ~50 KB each. Nothing here ever rewinds a thread, so only the
# latest checkpoint per thread is worth keeping.
PRUNE_THREAD_SQL = (
    "DELETE FROM checkpoints WHERE thread_id = ? AND checkpoint_id < "
    "(SELECT MAX(checkpoint_id) FROM checkpoints WHERE thread_id = ?)",
    "DELETE FROM writes WHERE thread_id = ? AND checkpoint_id NOT IN "
    "(SELECT checkpoint_id FROM checkpoints WHERE thread_id = ?)",
)
PRUNE_ALL_SQL = (
    "DELETE FROM checkpoints WHERE checkpoint_id NOT IN "
    "(SELECT MAX(checkpoint_id) FROM checkpoints GROUP BY thread_id, checkpoint_ns)",
    "DELETE FROM writes WHERE (thread_id, checkpoint_ns, checkpoint_id) NOT IN "
    "(SELECT thread_id, checkpoint_ns, checkpoint_id FROM checkpoints)",
)


async def _prune(saver: AsyncSqliteSaver, thread_key: str | None = None) -> None:
    """Drop superseded checkpoints for one thread, or for all of them."""
    try:
        async with saver.lock:
            for sql in PRUNE_ALL_SQL if thread_key is None else PRUNE_THREAD_SQL:
                params = () if thread_key is None else (thread_key, thread_key)
                await saver.conn.execute(sql, params)
            await saver.conn.commit()
    except Exception as exc:  # housekeeping must never break a chat turn
        log.warning("checkpoint prune failed: %s: %s", type(exc).__name__, exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if ON_RAILWAY and not ACCESS_TOKENS:
        # An open server on a public URL would let anyone spend the OpenAI key.
        raise RuntimeError("ACCESS_TOKENS is not set. Refusing to start a public server without it.")
    if ON_RAILWAY and not PERSISTENT_STORAGE:
        log.warning("No volume attached: conversations are lost on every redeploy.")
    if not ACCESS_TOKENS:
        log.warning("ACCESS_TOKENS is empty: the API is open (fine for local use only).")
    Path(CHECKPOINT_DB).parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(CHECKPOINT_DB) as saver:
        _state["checkpointer"] = saver
        await saver.setup()
        await _prune(saver)  # shrink whatever earlier runs left behind
        yield
    _state.clear()
    _graphs.clear()


app = FastAPI(title="ABA Fusion Flow Assistant", lifespan=lifespan)
# The extension's background worker calls this server with host permissions, so
# CORS only matters for the bundled test page and pages on the platform domain.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https://([a-z0-9-]+\.)*abafusion\.ai|http://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_graph():
    """Return the hierarchical flow graph (only one now)."""
    if "flow" not in _graphs:
        from app.agents.hierarchy import build_flow_graph

        _graphs["flow"] = build_flow_graph(checkpointer=_state["checkpointer"])
    return _graphs["flow"]


def current_user(authorization: str | None = Header(None)) -> str:
    """Resolve the caller from a Bearer token and return a stable user key.

    With no ACCESS_TOKENS configured (local dev) everyone is the same user.
    """
    if not ACCESS_TOKENS:
        return "local"
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and token:
        for valid in ACCESS_TOKENS:
            if hmac.compare_digest(token.encode(), valid.encode()):
                return hashlib.sha256(valid.encode()).hexdigest()[:16]
    raise HTTPException(status_code=401, detail="Missing or invalid access token")


def thread_config(user: str, thread_id: str) -> dict:
    """Namespace the client's thread id by user so one user can never read or
    continue another user's conversation, even by guessing its id."""
    if not THREAD_ID_RE.match(thread_id):
        raise HTTPException(status_code=400, detail="Invalid thread_id")
    return {"configurable": {"thread_id": f"{user}:{thread_id}"}}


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
    return {"status": "ok", "model": MODEL_NAME, "agents": AGENT_MODELS}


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
                for node, update in chunk.items():
                    ran_nodes.add(node)
                    if node != seen_node:
                        seen_node = node
                        yield _sse({"type": "node", "name": node})
                    # The clarifier's questions are formatted in code, not streamed
                    # by a model, so they arrive here whole rather than as tokens.
                    if node == "clarify" and update:
                        for msg in update.get("messages") or []:
                            if getattr(msg, "content", ""):
                                yield _sse({"type": "token", "content": msg.content})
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
            snapshot = await graph.aget_state(config)
            values = snapshot.values if snapshot else {}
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
    await _prune(_state["checkpointer"], config["configurable"]["thread_id"])
    yield _sse({"type": "done"})


def _stream_response(
    graph, config: dict, content: str, forced_route: str | None = None
) -> StreamingResponse:
    return StreamingResponse(
        _run_stream(graph, config, content, forced_route),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "") if isinstance(part, dict) else str(part) for part in content
    )


def _public_messages(messages) -> list[dict]:
    """The user-visible turns of a thread: chat text only, no tool traffic,
    and uploaded file bodies collapsed to their names."""
    out = []
    for msg in messages:
        text = _text_of(msg.content).strip()
        if msg.type == "human":
            headers = list(FILE_HEADER_RE.finditer(text))
            if headers:
                intro = text[: headers[0].start()].strip()
                if intro == DEFAULT_UPLOAD_INSTRUCTION:
                    intro = ""
                text = intro or f"Sent {', '.join(h.group(1) for h in headers)}"
            if text:
                out.append({"role": "user", "content": text})
        elif msg.type == "ai" and text:
            out.append({"role": "assistant", "content": text})
    return out


@app.get("/api/history")
async def history(thread_id: str, user: str = Depends(current_user)):
    """Replay a thread so the widget can restore the chat after a page refresh."""
    snapshot = await get_graph().aget_state(thread_config(user, thread_id))
    messages = (snapshot.values or {}).get("messages", []) if snapshot else []
    return {"messages": _public_messages(messages)}


@app.post("/api/chat")
async def chat(req: ChatRequest, user: str = Depends(current_user)):
    graph = get_graph()
    config = thread_config(user, req.thread_id)
    return _stream_response(graph, config, req.message, MODE_TO_ROUTE.get(req.mode))


@app.post("/api/upload")
async def upload(
    thread_id: str = Form("default"),
    message: str = Form(""),
    mode: str = Form("auto"),
    files: list[UploadFile] = File(...),
    user: str = Depends(current_user),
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
    config = thread_config(user, thread_id)
    return _stream_response(graph, config, content, MODE_TO_ROUTE.get(mode))
