"""End-to-end exercise of the hierarchical graph against the live model.

    .venv/bin/python scripts/test_hierarchy.py
"""

import json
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
from kb.linter import lint_ir  # noqa: E402

PROMPTS = [
    ("explain", "How does the Agent 1 Translator flow work? Walk me through its stages."),
    (
        "design",
        "Build me a flow that takes a webhook from the orchestrator, parses the request, "
        "runs an LLM extraction step, validates the result, wraps it in a response "
        "envelope and calls the orchestrator back.",
    ),
]


def main() -> int:
    graph = build_flow_graph()
    failures = 0

    for label, prompt in PROMPTS:
        print("=" * 78)
        print(f"[{label}] {prompt[:70]}...")
        print("=" * 78)
        config = {"configurable": {"thread_id": f"test-{label}"}}
        visited = []

        for chunk in graph.stream(
            {"messages": [HumanMessage(content=prompt)]}, config=config, stream_mode="updates"
        ):
            for node in chunk:
                visited.append(node)

        print("path:", " -> ".join(visited))
        state = graph.get_state(config).values

        if label == "explain":
            text = state["messages"][-1].content
            ok = visited[:2] == ["supervisor", "converse"] and len(text) > 80
            print(f"routed to converse: {'converse' in visited}")
            print("answer:", text[:400].replace("\n", " "))
            failures += 0 if ok else 1
            print("RESULT:", "PASS" if ok else "FAIL")
            continue

        ir = state.get("ir")
        lint = state.get("lint") or {}
        flow = state.get("flow_json")
        plan = state.get("plan") or {}

        print(f"plan: {plan.get('flow_name')} | archetype={plan.get('base_archetype')}")
        print(f"stages: {[s['name'] for s in plan.get('stages', [])]}")
        if ir:
            print("nodes:", [f"{n['id']}({n['type']})" for n in ir["nodes"]])
            print("edges:")
            for e in ir["edges"]:
                print(f"    {e['source']}.{e['source_output']} -> {e['target']}.{e['target_field']}")
        print(f"repairs used: {state.get('repairs', 0)}")
        print(f"lint: ok={lint.get('ok')} {lint.get('summary')}")
        for issue in lint.get("issues", []):
            print(f"    {issue['severity']} [{issue['code']}] {issue['message'][:110]}")

        # Independently re-verify what the graph produced.
        recheck = lint_ir(ir) if ir else {"ok": False}
        edges_ok = bool(flow) and len(flow["data"]["edges"]) == len(ir["edges"])
        handles_ok = bool(flow) and all(
            e["id"].startswith("xy-edge__") and "œ" in e["sourceHandle"]
            for e in flow["data"]["edges"]
        )
        print(f"independent lint: ok={recheck['ok']}")
        print(f"assembled: nodes={len(flow['data']['nodes']) if flow else 0} "
              f"edges={len(flow['data']['edges']) if flow else 0} "
              f"edge-count-match={edges_ok} handle-encoding={handles_ok}")

        if flow:
            out = Path("/tmp/claude-1000") / "generated_flow.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(flow, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"written: {out}")

        ok = bool(flow) and recheck["ok"] and edges_ok and handles_ok
        failures += 0 if ok else 1
        print("RESULT:", "PASS" if ok else "FAIL")

    print("\n" + ("all hierarchy checks passed" if not failures else f"{failures} check(s) failed"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
