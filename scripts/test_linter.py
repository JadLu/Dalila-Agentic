"""Negative tests: every linter rule must fire on a flow that breaks it.

    .venv/bin/python scripts/test_linter.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402
from kb import store  # noqa: E402
from kb.assembler import assemble_flow  # noqa: E402
from kb.components import get_template  # noqa: E402
from kb.linter import lint_ir  # noqa: E402


fixtures.require_marketplace()


def E(source: str, output: str, target: str, field: str) -> dict:
    return {"source": source, "source_output": output, "target": target, "target_field": field}


ROUTES = [
    {"route_category": "BILLING", "route_description": "Invoices, refunds, payments.", "output_value": ""},
    {"route_category": "TECHNICAL", "route_description": "Bugs, errors, outages.", "output_value": ""},
    {"route_category": "OTHER", "route_description": "Anything else.", "output_value": ""},
]

ROUTER_FLOW = {
    "nodes": [
        {"id": "in", "type": "ChatInput"},
        {"id": "m", "type": "OpenRouterComponent"},
        {"id": "r", "type": "SmartRouter", "params": {"routes": ROUTES}},
        {"id": "a", "type": "ChatOutput"}, {"id": "b", "type": "ChatOutput"},
        {"id": "c", "type": "ChatOutput"},
    ],
    "edges": [
        E("in", "message", "r", "input_text"), E("m", "model_output", "r", "llm"),
        E("r", "category_1_result", "a", "input_value"),
        E("r", "category_2_result", "b", "input_value"),
        E("r", "category_3_result", "c", "input_value"),
    ],
}

PROMPT_FLOW = {
    "nodes": [
        {"id": "in", "type": "ChatInput"},
        {"id": "p", "type": "Prompt Template",
         "params": {"template": "Customer: {question}\nTone: formal. Reply in {{json}}."}},
        {"id": "out", "type": "ChatOutput"},
    ],
    "edges": [E("in", "message", "p", "question"), E("p", "prompt", "out", "input_value")],
}

GOOD_PAIR = {
    "nodes": [
        {"id": "wh", "type": "Webhook"},
        {"id": "rp", "type": "RequestParser"},
    ],
    "edges": [
        {"source": "wh", "source_output": "output_data", "target": "rp", "target_field": "webhook_data"}
    ],
}

CASES: list[tuple[str, str, dict]] = [
    ("empty_flow", "empty_flow", {"nodes": [], "edges": []}),
    (
        "unknown component type",
        "unknown_component",
        {"nodes": [{"id": "a", "type": "TotallyMadeUp"}], "edges": []},
    ),
    (
        "unknown variant",
        "unknown_variant",
        {"nodes": [{"id": "a", "type": "RequestParser", "variant": "deadbeef"}], "edges": []},
    ),
    (
        "duplicate node id",
        "duplicate_node_id",
        {
            "nodes": [{"id": "dup", "type": "Webhook"}, {"id": "dup", "type": "ChatInput"}],
            "edges": [],
        },
    ),
    (
        "edge to missing node",
        "dangling_edge",
        {
            "nodes": [{"id": "wh", "type": "Webhook"}],
            "edges": [
                {"source": "wh", "source_output": "output_data", "target": "ghost", "target_field": "x"}
            ],
        },
    ),
    (
        "output that does not exist",
        "unknown_output",
        {
            "nodes": GOOD_PAIR["nodes"],
            "edges": [
                {"source": "wh", "source_output": "nope", "target": "rp", "target_field": "webhook_data"}
            ],
        },
    ),
    (
        "input field that does not exist",
        "unknown_input",
        {
            "nodes": GOOD_PAIR["nodes"],
            "edges": [
                {"source": "wh", "source_output": "output_data", "target": "rp", "target_field": "nope"}
            ],
        },
    ),
    (
        "Data wired into a Message port",
        "type_mismatch",
        {
            "nodes": GOOD_PAIR["nodes"],
            "edges": [
                {"source": "wh", "source_output": "output_data", "target": "rp", "target_field": "request"}
            ],
        },
    ),
    (
        "orphan node",
        "orphan_node",
        {
            "nodes": GOOD_PAIR["nodes"] + [{"id": "lonely", "type": "BpmnBuilder"}],
            "edges": GOOD_PAIR["edges"],
        },
    ),
    (
        "cycle",
        "cycle",
        {
            "nodes": [
                {"id": "rp", "type": "RequestParser"},
                {"id": "pe", "type": "ProcessExtractor"},
            ],
            "edges": [
                {"source": "rp", "source_output": "packet", "target": "pe", "target_field": "packet"},
                {"source": "pe", "source_output": "enriched", "target": "rp", "target_field": "webhook_data"},
            ],
        },
    ),
    (
        "no terminal node",
        "no_terminal",
        GOOD_PAIR,
    ),
    (
        "router with one connected route",
        "router_without_routes",
        {
            "nodes": [
                {"id": "in", "type": "ChatInput"},
                {"id": "m", "type": "OpenRouterComponent"},
                {"id": "r", "type": "SmartRouter", "params": {"routes": ROUTES[:2]}},
                {"id": "out", "type": "ChatOutput"},
            ],
            "edges": [
                E("in", "message", "r", "input_text"), E("m", "model_output", "r", "llm"),
                E("r", "category_1_result", "out", "input_value"),
            ],
        },
    ),
    (
        "router route that its routes table does not define",
        "unknown_output",
        {
            "nodes": [
                {"id": "in", "type": "ChatInput"},
                {"id": "m", "type": "OpenRouterComponent"},
                {"id": "r", "type": "SmartRouter", "params": {"routes": ROUTES[:2]}},
                {"id": "a", "type": "ChatOutput"}, {"id": "b", "type": "ChatOutput"},
            ],
            "edges": [
                E("in", "message", "r", "input_text"), E("m", "model_output", "r", "llm"),
                E("r", "category_1_result", "a", "input_value"),
                E("r", "category_3_result", "b", "input_value"),
            ],
        },
    ),
    (
        "model node used as shared config and as a step",
        "llm_input_wired",
        {
            "nodes": [
                {"id": "in", "type": "ChatInput"},
                {"id": "m", "type": "OpenRouterComponent"},
                {"id": "ag", "type": "Agent"},
                {"id": "out", "type": "ChatOutput"},
            ],
            "edges": [
                E("in", "message", "m", "input_value"), E("m", "model_output", "ag", "agent_llm"),
                E("in", "message", "ag", "input_value"), E("ag", "response", "out", "input_value"),
            ],
        },
    ),
    (
        "edge into a Prompt Template variable its text does not have",
        "unknown_input",
        {
            "nodes": [
                {"id": "in", "type": "ChatInput"},
                {"id": "p", "type": "Prompt Template", "params": {"template": "Answer: {question}"}},
                {"id": "out", "type": "ChatOutput"},
            ],
            "edges": [E("in", "message", "p", "context"), E("p", "prompt", "out", "input_value")],
        },
    ),
]

# Shapes the platform runs (they appear in real published exports) and that must lint
# without errors: branching is allowed.
VALID: list[tuple[str, dict]] = [
    (
        "parallel fan-out to two outputs",
        {
            "nodes": [
                {"id": "in", "type": "ChatInput"},
                {"id": "a", "type": "ChatOutput"}, {"id": "b", "type": "ChatOutput"},
            ],
            "edges": [E("in", "message", "a", "input_value"), E("in", "message", "b", "input_value")],
        },
    ),
    (
        "router with three custom routes",
        ROUTER_FLOW,
    ),
    (
        "model as a processing step (text in, text out)",
        {
            "nodes": [
                {"id": "in", "type": "ChatInput"},
                {"id": "m", "type": "OpenRouterComponent", "params": {"system_message": "Be brief."}},
                {"id": "out", "type": "ChatOutput"},
            ],
            "edges": [E("in", "message", "m", "input_value"), E("m", "text_output", "out", "input_value")],
        },
    ),
    (
        "agent with a Run Flow tool and a shared model",
        {
            "nodes": [
                {"id": "in", "type": "ChatInput"},
                {"id": "m", "type": "OpenRouterComponent"},
                {"id": "t", "type": "RunFlow"},
                {"id": "ag", "type": "Agent", "params": {"system_prompt": "Delegate to the tool."}},
                {"id": "out", "type": "ChatOutput"},
            ],
            "edges": [
                E("in", "message", "ag", "input_value"), E("m", "model_output", "ag", "agent_llm"),
                E("t", "component_as_tool", "ag", "tools"), E("ag", "response", "out", "input_value"),
            ],
        },
    ),
    (
        "prompt template with its own variables",
        PROMPT_FLOW,
    ),
]


def main() -> int:
    failures = 0

    print("=== negative cases: each must raise its rule ===")
    for label, expected_code, ir in CASES:
        result = lint_ir(ir)
        codes = {i["code"] for i in result["issues"]}
        hit = expected_code in codes
        if not hit:
            failures += 1
        print(f"[{'PASS' if hit else 'FAIL'}] {label:<34} expected={expected_code:<24} got={sorted(codes)}")

    print("\n=== platform shapes that must lint without errors ===")
    for label, ir in VALID:
        result = lint_ir(ir)
        if not result["ok"]:
            failures += 1
        print(f"[{'PASS' if result['ok'] else 'FAIL'}] {label:<46} {result['summary']}")
        for issue in result["errors"]:
            print(f"         - {issue['code']}: {issue['message'][:100]}")

    print("\n=== instance ports are assembled from params ===")
    router = next(n for n in assemble_flow(ROUTER_FLOW)["data"]["nodes"] if n["id"] == "r")
    outs = [(o["name"], o["display_name"]) for o in router["data"]["node"]["outputs"]]
    want = [("category_1_result", "BILLING"), ("category_2_result", "TECHNICAL"), ("category_3_result", "OTHER")]
    ok = outs == want
    failures += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] router outputs follow its routes        {outs}")

    prompt = next(n for n in assemble_flow(PROMPT_FLOW)["data"]["nodes"] if n["id"] == "p")["data"]["node"]
    ok = prompt["custom_fields"] == {"template": ["question"]} and "question" in prompt["template"] \
        and prompt["template"]["question"]["input_types"] == ["Message"] and "json" not in prompt["template"]
    failures += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] prompt variables become input fields    {prompt['custom_fields']}")

    agent = get_template("Agent")["raw_node"]["template"]
    ok = not agent["system_prompt"]["value"]
    failures += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] no harvested prompt leaks as a default  "
          f"{agent['system_prompt']['value'][:40]!r}")

    print("\n=== reference flows must lint clean ===")
    for slug, arch in store.snapshot().archetypes.items():
        ir = {
            "nodes": [
                {"id": n["id"], "type": n["type"], "variant": n["variant"], "params": n["params"]}
                for n in arch["nodes"]
            ],
            "edges": arch["edges"],
        }
        result = lint_ir(ir)
        clean = result["ok"] and not result["warnings"]
        if not clean:
            failures += 1
        print(f"[{'PASS' if clean else 'FAIL'}] {slug:<34} {result['summary']}")
        for issue in result["issues"]:
            print(f"         - {issue['severity']} {issue['code']}: {issue['message'][:90]}")

    print("\nlinter OK" if not failures else f"\n{failures} check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
