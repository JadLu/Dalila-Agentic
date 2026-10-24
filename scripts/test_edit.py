"""Edit-flow check against the live model: build, edit in auto mode, then ask.

    python scripts/test_edit.py

The server shows the "Insert into canvas" card whenever the assembler ran, so
"the assembler ran this turn" is what proves the card appears for an edit.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

fixtures.require_marketplace()

# These tests exercise the build pipeline itself; the clarify gate has its own
# test (test_clarify.py), so it is switched off here.
os.environ.setdefault("CLARIFY_THRESHOLD", "0")

from langchain_core.messages import HumanMessage  # noqa: E402

from app.agents.hierarchy import build_flow_graph  # noqa: E402

BUILD = (
    "Build a flow that triages support tickets. Billing tickets: ask the customer "
    "for their invoice number. Technical tickets: ask for the error log. Return the "
    "category and the follow-up question as JSON."
)
EDIT = (
    "Add a third category called 'account access' that asks for the customer's "
    "email address. Keep everything else as it is."
)
QUESTION = "Which component in this flow classifies the tickets?"


def turn(graph, config, text, forced_route=None):
    visited = []
    for chunk in graph.stream(
        {"messages": [HumanMessage(content=text)], "forced_route": forced_route},
        config=config,
        stream_mode="updates",
    ):
        visited.extend(chunk)
    print("  path:", " -> ".join(visited))
    return visited, graph.get_state(config).values


def prompts(ir):
    return " ".join(
        str(v)
        for n in ir["nodes"]
        for k, v in (n.get("params") or {}).items()
        if k in ("system_prompt", "repair_prompt")
    ).lower()


def check(label, ok):
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return 0 if ok else 1


def main() -> int:
    graph = build_flow_graph()
    config = {"configurable": {"thread_id": "test-edit"}}
    failures = 0

    print("[1] build")
    visited, state = turn(graph, config, BUILD)
    first = state["ir"]
    failures += check("assembler ran and a flow exists", "assembler" in visited and bool(state.get("flow_json")))
    print("  nodes:", [n["id"] for n in first["nodes"]])

    print("[2] edit (auto mode, no forced route)")
    visited, state = turn(graph, config, EDIT)
    second = state["ir"]
    print("  nodes:", [n["id"] for n in second["nodes"]])
    kept = {n["id"] for n in first["nodes"]} & {n["id"] for n in second["nodes"]}
    failures += check("routed to the design path", visited[:2] == ["supervisor", "clarify"] and "planner" in visited)
    failures += check("assembler ran, so the card is emitted", "assembler" in visited and bool(state.get("flow_json")))
    failures += check("planner treated it as an edit", bool((state.get("plan") or {}).get("edits_existing")))
    failures += check("existing nodes were kept", len(kept) >= len(first["nodes"]) - 1)
    failures += check("original rules survived", "invoice" in prompts(second) and "log" in prompts(second))
    failures += check("new rule was added", "email" in prompts(second) and "account" in prompts(second))
    print("  reply:", state["messages"][-1].content[:300].replace("\n", " "))

    print("[3] plain question afterwards")
    visited, state = turn(graph, config, QUESTION)
    failures += check("answered by converse, no rebuild", "converse" in visited and "assembler" not in visited)

    print("\n" + ("all edit checks passed" if not failures else f"{failures} check(s) failed"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
