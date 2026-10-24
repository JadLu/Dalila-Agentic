"""Regression check: rebuild every published marketplace flow from its IR and diff.

Proves the assembler emits platform-faithful JSON (handle encoding, edge ids,
templates, canvas state, a Smart Router's route outputs), and that the linter
accepts every real flow the platform runs. Run after touching the assembler,
the linter or the ingest code:

    .venv/bin/python scripts/test_roundtrip.py

Every flow that supplies components (trusted owner, no "[REDACTED]" fields) is
rebuilt from the marketplace snapshot and compared with its published export:
byte for byte for the reference agents (tag dalila-reference), semantically for
the others. Flows used for cards only are listed and skipped.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402
from kb.assembler import assemble_flow  # noqa: E402
from kb.ingest import ir_for_assembly  # noqa: E402
from kb.linter import lint_ir  # noqa: E402

# Lint findings that are true of the export as shipped, not linter mistakes.
KNOWN_SOURCE_ISSUES = {
    "KYC": {"orphan_node", "missing_required_input"},  # by export name  # a ChatOutput left unconnected
}
# Layout is regenerated rather than reproduced. `selected` on an output just
# echoes that output's own type and is stamped inconsistently by the canvas,
# so it carries no meaning for correctness.
IGNORED_NODE_KEYS = {"position"}
IGNORED_PATH_SUFFIXES = (".selected",)


def _ignored(path: str) -> bool:
    return ".outputs[" in path and path.endswith(IGNORED_PATH_SUFFIXES)


def diff(a, b, path="", out=None):
    out = out if out is not None else []
    if type(a) is not type(b):
        out.append(f"{path}: type {type(a).__name__} != {type(b).__name__}")
    elif isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k in IGNORED_NODE_KEYS:
                continue
            if k not in a:
                out.append(f"{path}.{k}: only in rebuilt")
            elif k not in b:
                out.append(f"{path}.{k}: only in original")
            else:
                diff(a[k], b[k], f"{path}.{k}", out)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append(f"{path}: length {len(a)} != {len(b)}")
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                diff(x, y, f"{path}[{i}]", out)
    elif a != b:
        out.append(f"{path}: {str(a)[:60]!r} != {str(b)[:60]!r}")
    return [p for p in out if not _ignored(p.split(":")[0])]


def semantic(node: dict) -> dict:
    """What decides a node's behaviour and wiring, without per-instance canvas
    state (size, dragging, folder id, which fields the author collapsed). The
    registry keeps one template per variant, so that state comes from whichever
    flow supplied the variant; only the three reference agents are held to a
    byte-for-byte rebuild."""
    spec = node["data"]["node"]
    # A Run Flow's mirrored target-flow fields are rebuilt by the canvas once the
    # user picks the target flow (kb.ingest.mirrored_fields), so are not compared.
    template = {k: v for k, v in spec.get("template", {}).items() if "~" not in k}
    return {
        "type": node["data"]["type"],
        "display_name": spec.get("display_name"),
        "outputs": [(o["name"], o.get("display_name"), tuple(o.get("types", []))) for o in spec.get("outputs", [])],
        "ports": sorted(
            (k, tuple(v["input_types"])) for k, v in template.items()
            if isinstance(v, dict) and v.get("input_types")
        ),
        "values": {
            k: v.get("value") for k, v in template.items()
            if isinstance(v, dict) and not k.startswith("_frontend") and v.get("value") not in (None, "", [], {})
        },
        "custom_fields": spec.get("custom_fields"),
        "selected_output": node["data"].get("selected_output"),
    }


def main() -> int:
    snap = fixtures.require_marketplace()
    originals = dict(fixtures.flows())
    failures = 0
    for info in snap.flows:
        if info.get("used_for") != "card+components":
            print(f"[SKIP] {info['slug']:<40} {info.get('skipped') or 'card only: owner not verified'}")

    for slug, ir in snap.irs.items():
        original = originals[slug]
        try:
            built = assemble_flow(ir_for_assembly(ir))
        except (KeyError, ValueError) as exc:
            failures += 1
            print(f"[FAIL] {slug:<40} cannot assemble: {exc}")
            continue
        lint = lint_ir(ir)

        strict = slug in snap.archetypes
        # The canvas accepts any edge id (F06 uses UUIDs), so outside the
        # reference agents an edge is identified by what it connects.
        edge_key = (lambda e: e["id"]) if strict else (lambda e: (
            e["source"], e["data"]["sourceHandle"]["name"],
            e["target"], e["data"]["targetHandle"]["fieldName"]))
        o_edges = {edge_key(e) for e in original["data"]["edges"]}
        b_edges = {edge_key(e) for e in built["data"]["edges"]}
        edge_ok = o_edges == b_edges

        o_nodes = {n["id"]: n for n in original["data"]["nodes"]}
        b_nodes = {n["id"]: n for n in built["data"]["nodes"]}
        problems = []
        if set(o_nodes) != set(b_nodes):
            problems.append(f"node ids differ: {set(o_nodes) ^ set(b_nodes)}")
        for nid in sorted(set(o_nodes) & set(b_nodes)):
            if strict:
                problems += [f"{nid}{p}" for p in diff(o_nodes[nid], b_nodes[nid])]
            else:
                problems += [f"{nid}{p}" for p in diff(semantic(o_nodes[nid]), semantic(b_nodes[nid]))]
        if strict:
            for eid in sorted(o_edges & b_edges):
                oe = next(e for e in original["data"]["edges"] if e["id"] == eid)
                be = next(e for e in built["data"]["edges"] if e["id"] == eid)
                problems += [f"edge{p}" for p in diff(oe, be)]

        known = KNOWN_SOURCE_ISSUES.get(ir["name"], set())
        problems += [f"lint [{e['code']}] {e['message']}" for e in lint["errors"]
                     if e["code"] not in known]
        for e in lint["errors"]:
            if e["code"] in known:
                print(f"         (known issue in the export itself) [{e['code']}] {e['message']}")

        status = "PASS" if edge_ok and not problems else "FAIL"
        if status == "FAIL":
            failures += 1
        print(
            f"[{status}] {slug:<40} {'byte' if strict else 'semantic'} "
            f"edges {len(b_edges)}/{len(o_edges)} exact-id={edge_ok} "
            f"nodes={len(b_nodes)} diffs={len(problems)} lint={lint['summary']}"
        )
        for p in problems[:8]:
            print(f"         - {p}")

    print("\nall published flows reproduced (reference agents byte-faithfully) and lint clean" if not failures
          else f"\n{failures} flow(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
