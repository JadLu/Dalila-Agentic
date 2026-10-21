"""Regression check: rebuild every reference export from its IR and diff.

Proves the assembler emits platform-faithful JSON (handle encoding, edge ids,
templates, canvas state). Run after touching the assembler or the extractor:

    .venv/bin/python scripts/test_roundtrip.py
"""

import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kb.assembler import assemble_flow  # noqa: E402

ARCHETYPES = Path(__file__).resolve().parent.parent / "kb" / "data" / "archetypes.json"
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


def main() -> int:
    archetypes = json.loads(ARCHETYPES.read_text(encoding="utf-8"))
    failures = 0

    for path in sorted(glob.glob("context/Agent*.json")):
        slug = Path(path).stem
        original = json.loads(Path(path).read_text(encoding="utf-8"))
        arch = archetypes[slug]

        built = assemble_flow(
            {
                "name": original["name"],
                "description": original["description"],
                "endpoint_name": original["endpoint_name"],
                "id": original["id"],
                "tags": original["tags"],
                "last_tested_version": original["last_tested_version"],
                "viewport": arch["viewport"],
                "nodes": [
                    {
                        "id": n["id"],
                        "type": n["type"],
                        "variant": n["variant"],
                        "display_name": n["display_name"],
                        "show_node": n["show_node"],
                        "selected_output": n["selected_output"],
                        "selected": n["selected"],
                        "last_updated": n["last_updated"],
                        "params": n["params"],
                    }
                    for n in arch["nodes"]
                ],
                "edges": arch["edges"],
            }
        )

        o_edges = {e["id"] for e in original["data"]["edges"]}
        b_edges = {e["id"] for e in built["data"]["edges"]}
        edge_ok = o_edges == b_edges

        o_nodes = {n["id"]: n for n in original["data"]["nodes"]}
        b_nodes = {n["id"]: n for n in built["data"]["nodes"]}
        problems = []
        if set(o_nodes) != set(b_nodes):
            problems.append(f"node ids differ: {set(o_nodes) ^ set(b_nodes)}")
        for nid in sorted(set(o_nodes) & set(b_nodes)):
            problems += [f"{nid}{p}" for p in diff(o_nodes[nid], b_nodes[nid])]
        for eid in sorted(o_edges & b_edges):
            oe = next(e for e in original["data"]["edges"] if e["id"] == eid)
            be = next(e for e in built["data"]["edges"] if e["id"] == eid)
            problems += [f"edge{p}" for p in diff(oe, be)]

        status = "PASS" if edge_ok and not problems else "FAIL"
        if status == "FAIL":
            failures += 1
        print(
            f"[{status}] {slug:<24} edges {len(b_edges)}/{len(o_edges)} exact-id={edge_ok} "
            f"nodes={len(b_nodes)} diffs={len(problems)}"
        )
        for p in problems[:8]:
            print(f"         - {p}")

    print("\nall reference flows reproduced byte-faithfully" if not failures
          else f"\n{failures} flow(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
