"""The monitor: watches the other agents' lint passes and writes every failing one
to Supabase (`agent_errors`, see supabase/agent_errors.sql).

It only ever writes. Dalila never reads, counts or caches these records: another
service reads them, and no agent's behaviour depends on past errors. A turn's
rows are sent once, then dropped.

Errors recorded: each linter pass that failed (and an assembly failure, which the
assembler reports as a lint), including passes a later repair fixed. Each error is
one row. No user text and no session/owner key is stored; the thread id is hashed.

Successes (`agent_successes`, supabase/agent_successes.sql): a turn where the
agents went all the way to the reply with a flow built and a clean final lint.
The row holds its start and finish timestamps, nothing else.
"""

import hashlib
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Literal

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from app.config import AGENT_MODELS, ERROR_LOG, FIXED_TEMPERATURE_PREFIXES, MONITOR_MODEL, require_api_key
from kb import store

log = logging.getLogger("uvicorn.error")

TABLE = "agent_errors"
SUCCESS_TABLE = "agent_successes"
MAX_MESSAGE = 2000
MAX_ROWS = 200  # one turn: 3 passes of a badly broken flow stays well under this

# Ids, quoted names and numbers vary between runs of the same mistake; without
# them, one error made twice gets the same fingerprint.
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"|`[^`]*`")
_NUMBER = re.compile(r"\b\d+\b|\b[0-9a-f]{8,}\b", re.IGNORECASE)

Blame = Literal["planner", "matcher", "registry", "assembler", "linter_rule", "unknown"]


def fingerprint(platform: str, code: str, message: str) -> str:
    shape = _NUMBER.sub("#", _QUOTED.sub("_", message or "")).lower()
    return hashlib.sha1(f"{platform}|{code}|{shape}".encode()).hexdigest()[:16]


def thread_hash(thread_key: str) -> str:
    return hashlib.sha256(thread_key.encode()).hexdigest()[:16]


class Cause(BaseModel):
    fingerprint: str
    likely_cause: str = Field(description="One sentence: why the agents produced this error.")
    blame: Blame = Field(description=(
        "planner: wrong stages; matcher: wrong IR (types, ports, params, edges); "
        "registry: a component lacks the port/field the design needs; assembler: "
        "IR -> JSON conversion bug; linter_rule: the rule looks wrong for a valid flow."
    ))


class Triage(BaseModel):
    causes: list[Cause]


TRIAGE_PROMPT = """You triage validation errors from Dalila, a multi-agent builder of
ABA Fusion flows (Langflow agentic flows and F-Automation workflows). The planner
designs stages, the matcher writes the IR (nodes, edges, params), a deterministic
assembler converts it, and a linter checks it. For each error fingerprint, give
the likely cause in one sentence and which part to blame. Be concrete; do not
restate the message."""


class TurnMonitor:
    """Collects one turn's failing lint passes from the graph's update stream."""

    def __init__(self, thread_key: str):
        self.thread_key = thread_key
        self.passes: list[dict] = []
        self.attempt = 0
        self.started_at = datetime.now(timezone.utc)
        self.replied = False

    def observe(self, node: str, update) -> None:
        if node == "reply":
            self.replied = True
        if not isinstance(update, dict):
            return
        if node == "repair":
            self.attempt = update.get("repairs", self.attempt + 1)
            return
        lint = update.get("lint")
        if node not in ("linter", "assembler") or not isinstance(lint, dict) or lint.get("ok", True):
            return
        if node == "assembler" and lint.get("summary") != "assembly failed":
            return
        self.passes.append({
            "node": node,
            "attempt": self.attempt,
            "errors": list(lint.get("errors") or []),
            "warning_codes": sorted({w.get("code", "") for w in lint.get("warnings") or []} - {""}),
        })

    def success(self, values: dict | None) -> dict | None:
        """The success row, when every agent ran through to a built, lint-clean flow."""
        if not (self.replied and values and values.get("flow_json")
                and (values.get("lint") or {}).get("ok")):
            return None
        return {"started_at": self.started_at.isoformat(),
                "finished_at": datetime.now(timezone.utc).isoformat()}

    def finish(self, values: dict | None) -> list[dict]:
        """One row per error, once the turn's final state is known."""
        if not self.passes:
            return []
        # None: the client left before the final state was read, so unknown.
        final_ok = None if values is None else bool((values.get("lint") or {}).get("ok"))
        values = values or {}
        ir = values.get("ir") or {}
        platform = ir.get("platform") or values.get("platform") or "agentic"
        node_types = sorted({n.get("type") or "" for n in ir.get("nodes") or []} - {""})[:100]
        turn, thread = str(uuid.uuid4()), thread_hash(self.thread_key)
        rows = []
        for p in self.passes:
            for err in p["errors"]:
                code = str(err.get("code") or "unknown")[:100]
                message = str(err.get("message") or "")[:MAX_MESSAGE]
                rows.append({
                    "turn_id": turn,
                    "thread_hash": thread,
                    "platform": platform if platform in ("agentic", "automation") else "agentic",
                    "node": p["node"],
                    "attempt": int(p["attempt"]),
                    "fixed_later": final_ok,
                    "code": code,
                    "severity": str(err.get("severity") or "error")[:20],
                    "message": message,
                    "fingerprint": fingerprint(platform, code, message),
                    "warning_codes": p["warning_codes"][:50],
                    "node_types": node_types,
                    "likely_cause": "",
                    "blame": "unknown",
                    "model": AGENT_MODELS.get("matcher", "")[:100],
                })
        return rows[:MAX_ROWS]


def _llm() -> ChatOpenAI:
    require_api_key()
    kwargs = {} if MONITOR_MODEL.startswith(FIXED_TEMPERATURE_PREFIXES) else {"temperature": 0}
    return ChatOpenAI(model=MONITOR_MODEL, **kwargs)


async def triage(rows: list[dict]) -> None:
    """Fill likely_cause and blame in place: one model call for the whole turn.
    Only error codes, messages and component types are sent, never user text."""
    distinct = {r["fingerprint"]: r for r in rows}
    listing = "\n".join(
        f"- {fp} [{r['platform']}, {r['node']}] {r['code']}: {r['message'][:500]}"
        for fp, r in distinct.items()
    )
    types = ", ".join(rows[0]["node_types"]) or "none"
    result = await _llm().with_structured_output(Triage).ainvoke([
        SystemMessage(content=TRIAGE_PROMPT),
        HumanMessage(content=f"Component types in the flow: {types}\n\nErrors:\n{listing}"),
    ])
    causes = {c.fingerprint: c for c in result.causes}
    for row in rows:
        cause = causes.get(row["fingerprint"])
        if cause:
            row["likely_cause"] = cause.likely_cause[:500]
            row["blame"] = cause.blame


async def record(rows: list[dict], transport: httpx.AsyncBaseTransport | None = None,
                 table: str = TABLE) -> None:
    """Insert the rows with the anon key. return=minimal: anon may not SELECT."""
    base, headers = store._client()
    async with httpx.AsyncClient(transport=transport, timeout=15) as client:
        res = await client.post(
            base + table, json=rows,
            headers={**headers, "Content-Type": "application/json", "Prefer": "return=minimal"},
        )
        res.raise_for_status()


async def report(monitor: TurnMonitor, values: dict | None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
    """Write a finished turn's errors (triaged) and, if it built a flow, its
    success. Never raises: the monitor must not affect the turn it watches."""
    if ERROR_LOG == "off":
        return
    try:
        rows = monitor.finish(values)
        if rows:
            try:
                await triage(rows)
            except Exception as exc:  # rows are still worth saving without a cause
                log.warning("error monitor: triage failed: %s", type(exc).__name__)
            await record(rows, transport)
    except Exception as exc:
        log.warning("error monitor: record failed: %s", type(exc).__name__)
    try:
        success = monitor.success(values)
        if success:
            await record([success], transport, SUCCESS_TABLE)
    except Exception as exc:
        log.warning("error monitor: success record failed: %s", type(exc).__name__)
