"""Error monitor (app/agents/monitor.py), offline: rows from a turn's lint passes,
what is written to Supabase and how, and that the monitor never touches the turn.

    python scripts/test_monitor.py
"""

import asyncio
import base64
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_claims = base64.urlsafe_b64encode(json.dumps({"role": "anon"}).encode()).decode().rstrip("=")
ANON = f"eyJhbGciOiJIUzI1NiJ9.{_claims}.sig"
os.environ["SUPABASE_URL"] = "https://example.supabase.co"
os.environ["SUPABASE_ANON_KEY"] = ANON
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
os.environ["ERROR_LOG"] = "on"

import httpx  # noqa: E402

from app import server  # noqa: E402
from app.agents import monitor  # noqa: E402

THREAD_KEY = "ownerkeyabcdef0123456789:my-thread"
USER_TEXT = "Build me a secret billing triage for ACME"


def check(label: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        raise SystemExit(1)


def lint(ok, *codes, summary="2 error(s)"):
    errors = [{"severity": "error", "code": c, "message": f"Node 'llm_{i}' port 'x{i}' wrong on edge 3{i}"}
              for i, c in enumerate(codes)]
    return {"ok": ok, "errors": errors, "warnings": [{"code": "branch_unwired"}], "issues": errors,
            "summary": summary}


FINAL = {"ir": {"platform": "agentic", "nodes": [{"type": "ChatInput"}, {"type": "Agent"}]},
         "lint": lint(True), "flow_json": {"data": {}}, "messages": [USER_TEXT]}

UPDATES = [
    ("supervisor", {"route": "design"}),
    ("matcher", {"ir": {}}),
    ("assembler", {"flow_json": {}, "lint": None}),
    ("linter", {"lint": lint(False, "orphan_node", "type_mismatch")}),
    ("repair", {"repairs": 1}),
    ("matcher", {"ir": {}}),
    ("assembler", {"flow_json": None, "lint": lint(False, "assembly_failed", summary="assembly failed")}),
    ("linter", {}),
    ("repair", {"repairs": 2}),
    ("assembler", {"flow_json": {}, "lint": None}),
    ("linter", {"lint": lint(True)}),
    ("reply", {"messages": []}),
]


def watched(values=FINAL):
    w = monitor.TurnMonitor(THREAD_KEY)
    for node, update in UPDATES:
        w.observe(node, update)
    return w, w.finish(values)


class Recorder:
    """A mock transport: what the monitor sends, and nothing is ever answered with data."""

    def __init__(self, status=201):
        self.requests, self.status = [], status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status)

    @property
    def transport(self):
        return httpx.MockTransport(self)


async def no_triage(rows):
    for r in rows:
        r["likely_cause"], r["blame"] = "matcher wired a port that does not exist", "matcher"


async def broken_triage(rows):
    raise RuntimeError("model down")


def main() -> None:
    w, rows = watched()
    check("only failing passes are kept", [(p["node"], p["attempt"]) for p in w.passes]
          == [("linter", 0), ("assembler", 1)])
    check("one row per error", [r["code"] for r in rows] == ["orphan_node", "type_mismatch", "assembly_failed"])
    check("fixed_later follows the final lint", all(r["fixed_later"] is True for r in rows))
    check("platform and node types come from the final IR",
          rows[0]["platform"] == "agentic" and rows[0]["node_types"] == ["Agent", "ChatInput"])
    check("warning codes kept", rows[0]["warning_codes"] == ["branch_unwired"])
    check("one turn id per turn", len({r["turn_id"] for r in rows}) == 1)
    blob = json.dumps(rows)
    check("no user text and no owner key in a row", USER_TEXT not in blob and "ownerkey" not in blob
          and "my-thread" not in blob)
    check("thread is a 16-hex hash", rows[0]["thread_hash"] == monitor.thread_hash(THREAD_KEY)
          and len(rows[0]["thread_hash"]) == 16)

    a = monitor.fingerprint("agentic", "orphan_node", "Node 'llm_1' on edge 12 is orphan")
    b = monitor.fingerprint("agentic", "orphan_node", "Node 'judge' on edge 7 is orphan")
    c = monitor.fingerprint("agentic", "type_mismatch", "Node 'judge' on edge 7 is orphan")
    check("fingerprint ignores names and numbers, not the code", a == b and a != c)

    _, unknown = watched(values=None)
    check("client gone before final state: fixed_later unknown", all(r["fixed_later"] is None for r in unknown))
    check("no failing pass, no rows", monitor.TurnMonitor(THREAD_KEY).finish(FINAL) == [])

    # Writing: one anon POST with return=minimal, triage filled in.
    monitor.triage = no_triage
    rec = Recorder()
    w, _ = watched()
    asyncio.run(monitor.report(w, FINAL, rec.transport))
    check("one request for the errors, one for the success", len(rec.requests) == 2)
    req = rec.requests[0]
    check("write-only: a POST to agent_errors", req.method == "POST"
          and req.url.path == "/rest/v1/agent_errors")
    check("anon key, return=minimal", req.headers["apikey"] == ANON
          and req.headers["Prefer"] == "return=minimal")
    sent = json.loads(req.content)
    check("triage fills cause and blame", sent[0]["blame"] == "matcher" and sent[0]["likely_cause"])
    win = rec.requests[1]
    success = json.loads(win.content)
    check("success: a POST to agent_successes", win.method == "POST"
          and win.url.path == "/rest/v1/agent_successes" and win.headers["Prefer"] == "return=minimal")
    check("success holds timestamps only", len(success) == 1
          and set(success[0]) == {"started_at", "finished_at"}
          and success[0]["started_at"] <= success[0]["finished_at"])

    check("no success when the final lint failed", w.success({**FINAL, "lint": lint(False, "x")}) is None)
    check("no success without a flow", w.success({**FINAL, "flow_json": None}) is None)
    check("no success when the client left first", w.success(None) is None)
    asked = monitor.TurnMonitor(THREAD_KEY)
    asked.observe("clarify", {"awaiting_answers": True})
    check("no success for a turn that never reached the reply", asked.success(FINAL) is None)

    # A failing triage still records; a failing write never raises.
    monitor.triage = broken_triage
    rec = Recorder()
    asyncio.run(monitor.report(watched()[0], FINAL, rec.transport))
    check("triage failure still records", len(rec.requests) == 2
          and json.loads(rec.requests[0].content)[0]["blame"] == "unknown")
    asyncio.run(monitor.report(watched()[0], FINAL, Recorder(status=401).transport))
    check("record failure never raises", True)

    os.environ["SUPABASE_ANON_KEY"] = "sb_secret_abc"
    rec = Recorder()
    asyncio.run(monitor.report(watched()[0], FINAL, rec.transport))
    check("a service key is refused, nothing sent", rec.requests == [])
    os.environ["SUPABASE_ANON_KEY"] = ANON

    monitor.ERROR_LOG = "off"
    rec = Recorder()
    asyncio.run(monitor.report(watched()[0], FINAL, rec.transport))
    check("ERROR_LOG=off sends nothing", rec.requests == [])
    monitor.ERROR_LOG = "on"

    # Dalila stays blind: health and the SSE stream are unchanged.
    check("health never mentions the monitor", "monitor" not in json.dumps(server.health()).lower())
    asyncio.run(stream_check())


class FakeGraph:
    updates = UPDATES

    async def astream(self, *_args, **_kwargs):
        for node, update in self.updates:
            yield "updates", {node: update}

    async def aget_state(self, _config):
        return type("Snap", (), {"values": FINAL})()


async def stream_check() -> None:
    reported = []

    async def fake_report(watcher, values, transport=None):
        reported.append((len(watcher.passes), values))

    real, monitor.report = monitor.report, fake_report
    server._state["checkpointer"] = object()  # _prune swallows its own failure
    config = {"configurable": {"thread_id": THREAD_KEY}}
    events = [json.loads(e[6:]) async for e in server._run_stream(FakeGraph(), config, USER_TEXT)]
    await asyncio.gather(*server._monitor_tasks)
    kinds = {e["type"] for e in events}
    check("stream events unchanged", kinds == {"node", "lint", "flow_json", "done"} and events[-1]["type"] == "done")
    check("no event carries error-log data", "fingerprint" not in json.dumps(events))
    check("the turn's passes were handed to the monitor", reported == [(2, FINAL)])

    reported.clear()
    clean = [("supervisor", {"route": "design"}), ("assembler", {"flow_json": {}, "lint": None}),
             ("linter", {"lint": lint(True)}), ("reply", {"messages": []})]
    FakeGraph.updates = clean
    events = [e async for e in server._run_stream(FakeGraph(), config, USER_TEXT)]
    await asyncio.gather(*server._monitor_tasks)
    FakeGraph.updates = UPDATES
    check("a clean build is handed over too (for its success)", len(reported) == 1 and reported[0][0] == 0)
    monitor.report = real


if __name__ == "__main__":
    main()
    print("All monitor checks passed.")
