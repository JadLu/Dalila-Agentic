"""FastAPI bridge: SSE streaming endpoint plus a static test UI for Chrome."""

import asyncio
import hmac
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel

from app import sessions
from app.agents import monitor
from app.config import (
    ACCESS_TOKENS,
    AGENT_MODELS,
    CHAT_DATABASE_URL,
    CHAT_PER_DAY,
    CHAT_PER_MINUTE,
    CHAT_RETENTION_DAYS,
    CHECKPOINT_DB,
    IP_PER_MINUTE,
    MODEL_NAME,
    ON_RAILWAY,
    PERSISTENT_STORAGE,
    SESSION_PEPPER,
    SESSIONS_PER_HOUR,
)
from app.files import extract_text
from kb import store

log = logging.getLogger("uvicorn.error")

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Nodes whose tokens are meant for the user. Planner/matcher emit structured
# JSON, so streaming them would spray schema into the chat.
USER_FACING_NODES = {"respond", "converse", "reply"}

# Total budget for a single upload turn, across all attached files combined.
MAX_UPLOAD_CHARS = 150_000
# The widget allows 5 MB per file; the server enforces it too.
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES = 10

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

# The canvas the widget runs on, as the extension reports it: the supervisor
# builds for that platform unless the request clearly belongs to the other one.
PLATFORMS = {"agentic", "automation"}

# Matches the per-file header that /api/upload prepends to each attachment.
FILE_HEADER_RE = re.compile(r"^### File: (.+)$", re.MULTILINE)

# One checkpointer per process, opened on startup. It persists every thread, so a
# conversation survives page refreshes and server restarts: in Postgres
# (CHAT_DATABASE_URL, production) or, for local runs only, a SQLite file.
_state: dict = {}
_graphs: dict = {}
# Error-monitor writes still in flight (a bare create_task can be garbage collected).
_monitor_tasks: set = set()

# The checkpointer writes the whole state (messages plus the built flow, which can
# be ~50 KB) after every node, so a single design turn appends ~8 checkpoints of
# ~50 KB each. Nothing here ever rewinds a thread, so only the latest checkpoint
# per thread is worth keeping.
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
# Postgres keeps each checkpoint's creation time in its JSON body.
EXPIRED_THREADS_SQL = (
    "SELECT thread_id FROM checkpoints GROUP BY thread_id "
    "HAVING max((checkpoint->>'ts')::timestamptz) < now() - make_interval(days => %s)"
)
PURGE_EVERY_SECONDS = 3600


def _is_postgres(saver) -> bool:
    return not isinstance(saver, AsyncSqliteSaver)


async def _prune(saver, thread_key: str | None = None) -> None:
    """Drop superseded checkpoints for one thread, or (SQLite) for all of them."""
    try:
        if _is_postgres(saver):
            if thread_key is not None:
                await saver.aprune([thread_key], strategy="keep_latest")
            return
        async with saver.lock:
            for sql in PRUNE_ALL_SQL if thread_key is None else PRUNE_THREAD_SQL:
                params = () if thread_key is None else (thread_key, thread_key)
                await saver.conn.execute(sql, params)
            await saver.conn.commit()
    except Exception as exc:  # pruning is housekeeping; never fail a turn over it
        log.warning("checkpoint prune failed: %s", type(exc).__name__)


async def _thread_ids(saver, prefix: str) -> list[str]:
    """Every stored thread id starting with `prefix` (an owner key, hex only)."""
    like = prefix + "%"
    if _is_postgres(saver):
        async with saver.conn.connection() as conn:
            cur = await conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints WHERE thread_id LIKE %s", (like,)
            )
            return [row["thread_id"] for row in await cur.fetchall()]
    async with saver.lock:
        cur = await saver.conn.execute(
            "SELECT DISTINCT thread_id FROM checkpoints WHERE thread_id LIKE ?", (like,)
        )
        return [row[0] for row in await cur.fetchall()]


async def _purge_expired(saver) -> int:
    """Delete threads idle for more than CHAT_RETENTION_DAYS (Postgres store)."""
    if not _is_postgres(saver) or CHAT_RETENTION_DAYS <= 0:
        return 0
    async with saver.conn.connection() as conn:
        cur = await conn.execute(EXPIRED_THREADS_SQL, (CHAT_RETENTION_DAYS,))
        expired = [row["thread_id"] for row in await cur.fetchall()]
    for thread_id in expired:
        await saver.adelete_thread(thread_id)
    if expired:
        log.info("retention: deleted %d expired thread(s)", len(expired))
    return len(expired)


async def _purge_loop(saver) -> None:
    while True:
        try:
            await _purge_expired(saver)
        except Exception as exc:
            log.warning("retention purge failed: %s", type(exc).__name__)
        await asyncio.sleep(PURGE_EVERY_SECONDS)


def _check_chat_dsn(dsn: str) -> None:
    """Refuse a chat database reached over the public internet without TLS.
    Railway's private network (*.railway.internal) is already encrypted."""
    host = urlparse(dsn).hostname or ""
    private = (not host  # a Unix socket
               or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".railway.internal"))
    if not private and not re.search(r"[?&]sslmode=(require|verify-ca|verify-full)\b", dsn):
        raise RuntimeError("CHAT_DATABASE_URL must use sslmode=require (or verify-full) "
                           "unless it is a private Railway or local address.")


@asynccontextmanager
async def _open_checkpointer():
    if CHAT_DATABASE_URL:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        _check_chat_dsn(CHAT_DATABASE_URL)
        # prepare_threshold=None: safe behind a transaction-mode pooler too.
        async with AsyncConnectionPool(
            CHAT_DATABASE_URL, min_size=1, max_size=10, open=False,
            kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
        ) as pool:
            saver = AsyncPostgresSaver(pool)
            await saver.setup()
            yield saver
        return
    Path(CHECKPOINT_DB).parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(CHECKPOINT_DB) as saver:
        await saver.setup()
        yield saver


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if ON_RAILWAY:
        # An open server on a public URL would let anyone spend the OpenAI key.
        missing = [name for name, value in (("ACCESS_TOKENS", ACCESS_TOKENS),
                                            ("SESSION_PEPPER", SESSION_PEPPER),
                                            ("CHAT_DATABASE_URL", CHAT_DATABASE_URL)) if not value]
        if missing:
            raise RuntimeError(f"{', '.join(missing)} not set. Refusing to start a public server without it.")
    if not ACCESS_TOKENS:
        log.warning("ACCESS_TOKENS is empty: the API is open (fine for local use only).")
    if not SESSION_PEPPER:
        log.warning("SESSION_PEPPER is empty: sessions use a development pepper (local use only).")
    if not PERSISTENT_STORAGE:
        log.warning("No CHAT_DATABASE_URL: conversations go to a local SQLite file.")
    if os.getenv("SUPABASE_SERVICE_ROLE_KEY"):
        log.warning("SUPABASE_SERVICE_ROLE_KEY is set but never used: remove it from this server's environment.")
    try:
        log.info("flow store: %s", store.summary())
    except store.StoreUnavailable as exc:
        if ON_RAILWAY:
            raise
        log.warning("%s: building flows fails until the marketplace can be read.", exc)
    async with _open_checkpointer() as saver:
        _state["checkpointer"] = saver
        await _prune(saver)  # shrink whatever earlier runs left behind
        purger = asyncio.create_task(_purge_loop(saver))
        try:
            yield
        finally:
            purger.cancel()
    _state.clear()
    _graphs.clear()


app = FastAPI(title="ABA Fusion Flow Assistant", lifespan=lifespan)
# The extension's background worker calls this server with host permissions, so
# CORS only matters for the bundled test page and pages on the platform domain.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https://([a-z0-9-]+\.)*abafusion\.ai|http://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Dalila-Session"],
)


def get_graph():
    """Return the hierarchical flow graph (only one now)."""
    if "flow" not in _graphs:
        from app.agents.hierarchy import build_flow_graph

        _graphs["flow"] = build_flow_graph(checkpointer=_state["checkpointer"])
    return _graphs["flow"]


def require_access(authorization: str | None = Header(None)) -> None:
    """The service gate: a valid ACCESS_TOKENS bearer (open when none are set)."""
    if not ACCESS_TOKENS:
        return
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and token:
        for valid in ACCESS_TOKENS:
            if hmac.compare_digest(token.encode(), valid.encode()):
                return
    raise HTTPException(status_code=401, detail="Missing or invalid access token")


def current_user(
    _gate: None = Depends(require_access),
    x_dalila_session: str | None = Header(None),
) -> str:
    """The owner key of the caller's anonymous session (app/sessions.py)."""
    owner = sessions.owner_key(x_dalila_session)
    if owner is None:
        raise HTTPException(status_code=401, detail="session_required")
    return owner


_session_limit = sessions.RateLimiter(SESSIONS_PER_HOUR, 3600)
_turn_minute = sessions.RateLimiter(CHAT_PER_MINUTE, 60)
_turn_day = sessions.RateLimiter(CHAT_PER_DAY, 86400)
_ip_minute = sessions.RateLimiter(IP_PER_MINUTE, 60)


def turn_user(request: Request, user: str = Depends(current_user)) -> str:
    """current_user, within the per-session and per-address turn limits."""
    ip = sessions.client_ip(request.headers, request.client.host if request.client else None)
    if not (_ip_minute.allow(ip) and _turn_minute.allow(user) and _turn_day.allow(user)):
        raise HTTPException(status_code=429, detail="Too many requests, slow down and try again shortly.")
    return user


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
    platform: str | None = None  # "agentic" | "automation": the canvas the widget is on


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/privacy")
def privacy():
    """The privacy policy the Chrome Web Store listing links to (no token needed)."""
    from html import escape

    contact = os.getenv("PRIVACY_CONTACT", "").strip()
    page = (STATIC_DIR / "privacy.html").read_text(encoding="utf-8")
    page = page.replace("{{RETENTION}}", str(CHAT_RETENTION_DAYS)).replace(
        "{{UPDATED}}", os.getenv("PRIVACY_UPDATED", "October 26, 2026")
    ).replace(
        "{{CONTACT}}",
        f"<h2>Contact</h2><p>Questions or deletion requests: {escape(contact)}</p>" if contact else "",
    )
    return HTMLResponse(page)


@app.get("/api/health")
def health():
    try:
        flows = "degraded" if store.snapshot().degraded else "ok"
    except store.StoreUnavailable:
        flows = "unavailable"
    chat = "postgres" if CHAT_DATABASE_URL else "sqlite"
    return {"status": "ok", "model": MODEL_NAME, "agents": AGENT_MODELS, "flows": flows, "chat_store": chat}


@app.get("/api/flows/status")
def flows_status(_gate: None = Depends(require_access)):
    """What the builder learned from the marketplace, and why a flow was skipped."""
    try:
        return store.summary()
    except store.StoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.post("/api/session")
def new_session(request: Request, _gate: None = Depends(require_access)):
    """A new anonymous session secret, returned once. The extension stores it."""
    ip = sessions.client_ip(request.headers, request.client.host if request.client else None)
    if not _session_limit.allow(ip):
        raise HTTPException(status_code=429, detail="Too many new sessions from this address.")
    return {"session": sessions.issue()}


async def _run_stream(graph, config: dict, content: str, forced_route: str | None = None,
                      platform: str | None = None):
    seen_node = None
    ran_nodes = set()
    watcher = monitor.TurnMonitor(config["configurable"]["thread_id"])
    values = None
    try:
        async for mode, chunk in graph.astream(
            {"messages": [HumanMessage(content=content)], "forced_route": forced_route,
             "platform_hint": platform if platform in PLATFORMS else None},
            config=config,
            stream_mode=["updates", "messages"],
        ):
            if mode == "updates":
                for node, update in chunk.items():
                    ran_nodes.add(node)
                    watcher.observe(node, update)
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
                built_for = (values.get("ir") or {}).get("platform") or "agentic"
                yield _sse({"type": "flow_json", "platform": built_for, "payload": values["flow_json"]})
    except Exception as exc:  # surface errors in the UI instead of a dead stream
        yield _sse({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
    finally:
        # After the stream (or a client that went away): the user never waits for it.
        if watcher.passes or watcher.replied:
            task = asyncio.create_task(monitor.report(watcher, values))
            _monitor_tasks.add(task)
            task.add_done_callback(_monitor_tasks.discard)
    await _prune(_state["checkpointer"], config["configurable"]["thread_id"])
    yield _sse({"type": "done"})


def _stream_response(
    graph, config: dict, content: str, forced_route: str | None = None, platform: str | None = None
) -> StreamingResponse:
    return StreamingResponse(
        _run_stream(graph, config, content, forced_route, platform),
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


@app.delete("/api/history")
async def delete_history(thread_id: str, user: str = Depends(current_user)):
    """Erase one conversation of this session, checkpoints and all."""
    await _state["checkpointer"].adelete_thread(thread_config(user, thread_id)["configurable"]["thread_id"])
    return {"deleted": 1}


@app.delete("/api/session")
async def delete_session(user: str = Depends(current_user)):
    """Erase every conversation this session owns."""
    saver = _state["checkpointer"]
    threads = await _thread_ids(saver, f"{user}:")
    for thread_id in threads:
        await saver.adelete_thread(thread_id)
    return {"deleted": len(threads)}


@app.post("/api/chat")
async def chat(req: ChatRequest, user: str = Depends(turn_user)):
    graph = get_graph()
    config = thread_config(user, req.thread_id)
    return _stream_response(graph, config, req.message, MODE_TO_ROUTE.get(req.mode), req.platform)


@app.post("/api/upload")
async def upload(
    thread_id: str = Form("default"),
    message: str = Form(""),
    mode: str = Form("auto"),
    platform: str = Form(""),
    files: list[UploadFile] = File(...),
    user: str = Depends(turn_user),
):
    """Accept spec/documentation files and feed their text into the same
    hierarchical graph as a normal chat turn, so the supervisor can route it
    straight to the planner/matcher/assembler chain and produce flow JSON."""
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=413, detail=f"At most {MAX_FILES} files per message.")
    sections = []
    for upload_file in files:
        data = await upload_file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail=f"{upload_file.filename}: larger than 5 MB.")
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
    return _stream_response(graph, config, content, MODE_TO_ROUTE.get(mode), platform or None)
