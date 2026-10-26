"""Automation workflows against the live models: the supervisor picks the right
platform, and a request made on the automation canvas comes out as a lint-clean
F-Automation workflow that carries the request's rules.

    .venv/bin/python scripts/test_automation_live.py

Reads the published flows like the server does. AUTOMATION_EXAMPLES_DIR pins a
folder of automation exports instead (trusted), e.g. while the marketplace is
unreachable.
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("CLARIFY_THRESHOLD", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langchain_core.messages import HumanMessage  # noqa: E402

from app.agents.hierarchy import build_flow_graph, supervisor  # noqa: E402
from kb import automation, store  # noqa: E402

FAILURES = []

ROUTING = [
    # (canvas open, message, expected platform)
    ("automation", "Every weekday at 8am, read yesterday's orders from Postgres and post a summary to Slack #sales.",
     "automation"),
    # The open canvas wins, even when the request sounds like the other platform...
    ("automation", "Update our Supabase dashboard table and confirm on Slack.", "automation"),
    ("agentic", "Chaque matin à 9h, lis les nouvelles lignes de notre Google Sheet et envoie un email de relance.",
     "agentic"),
    # ...unless the user explicitly names the other one.
    ("agentic", "Crée-moi un workflow d'automation: chaque matin à 9h, relance par email les lignes du Google Sheet.",
     "automation"),
    ("automation", "Build an agentic Langflow flow: a chat assistant answering from our HR policy PDFs.", "agentic"),
    (None, "When our webhook receives a contact form, save it in Postgres and reply 200 with the record id.",
     "automation"),
]

REQUEST = (
    "Build an automation: a webhook receives support tickets as JSON {email, subject, message}. "
    "An AI agent classifies each ticket as BILLING, TECHNICAL or OTHER and rates urgency 1-5. "
    "If urgency is 4 or more, post an alert to Slack #support-urgent with the subject and category; "
    "otherwise just log it. Always reply to the caller with 200 and the category."
)


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def pin_examples() -> None:
    folder = os.getenv("AUTOMATION_EXAMPLES_DIR")
    if not folder:
        return
    rows = []
    for i, path in enumerate(sorted(Path(folder).glob("*.json"))):
        export = json.loads(path.read_text(encoding="utf-8"))
        if automation.is_automation_export(export):
            rows.append({"slug": f"example-{i}", "title": automation.graph_of(export).get("name"),
                         "json_schema": export, "trusted": True})
    store.use_flows(rows)
    print(f"[INFO] pinned {len(rows)} automation example(s) from {folder}")


def main() -> int:
    pin_examples()
    for hint, text, expected in ROUTING:
        out = supervisor({"messages": [HumanMessage(content=text)], "platform_hint": hint})
        check(f"routing ({hint or 'no canvas'}): {text[:60]}…", out["platform"] == expected,
              f"got {out['platform']}")

    graph = build_flow_graph()
    config = {"configurable": {"thread_id": "automation-live"}}
    state = graph.invoke({"messages": [HumanMessage(content=REQUEST)], "forced_route": None,
                          "platform_hint": "automation"}, config)
    ir, lint, flow = state.get("ir") or {}, state.get("lint") or {}, state.get("flow_json") or {}
    check("built for automation", state.get("platform") == "automation" and ir.get("platform") == "automation")
    check("lint clean", bool(lint.get("ok")), json.dumps(lint.get("errors"), ensure_ascii=False)[:600])
    check("export re-reads as an automation workflow", automation.is_automation_export([flow]))
    types = [n["type"] for n in ir.get("nodes", [])]
    check("starts with a webhook and answers it", "webhook" in types and "respond-to-webhook" in types, str(types))
    check("agent with an LLM node", "agent" in types and any(t.endswith("-llm") for t in types), str(types))
    check("branches on urgency", "if-else" in types or "switch" in types, str(types))
    text = json.dumps(ir, ensure_ascii=False)
    check("carries the request's rules", all(k in text for k in ("BILLING", "TECHNICAL", "support-urgent")))
    check("no credential written", not any(automation.has_secret(n.get("params") or {}) for n in ir.get("nodes", [])))
    answer = state["messages"][-1].content
    print("\n--- reply ---\n" + answer + "\n-------------")
    print("nodes:", [(n["id"], n["type"]) for n in ir.get("nodes", [])])
    store.use_flows(None)
    print(f"\n{len(FAILURES)} failure(s)" + (f": {', '.join(FAILURES)}" if FAILURES else ""))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
