"""Negative tests: every linter rule must fire on a flow that breaks it.

    .venv/bin/python scripts/test_linter.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kb.linter import lint_ir  # noqa: E402

ARCHETYPES = Path(__file__).resolve().parent.parent / "kb" / "data" / "archetypes.json"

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

    print("\n=== reference flows must lint clean ===")
    for slug, arch in json.loads(ARCHETYPES.read_text(encoding="utf-8")).items():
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
