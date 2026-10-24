"""Import the platform's own native components (Prompt Template, Agent, Parser,
If-Else, Smart Router, SQL Database, Supabase...) so the builder is no longer
limited to the parts of the three reference agents.

The builder can only assemble a type whose real node template is in the
registry. The reference exports contain just 15 types, so everything else the
platform offers is unbuildable until its template is supplied. Two ways:

1. A dump of the platform's component catalog (preferred). While logged in on
   the canvas, run this in the browser console; it downloads the file:

     (async()=>{const r=await fetch('/api/v1/all',{credentials:'include'});
     const a=document.createElement('a');a.href=URL.createObjectURL(await r.blob());
     a.download='platform_components.json';a.click();})()

2. The component index shipped with `lfx` (Langflow's executor), the catalog
   the platform itself is built from. Langflow 1.7.x pins lfx 0.2.x, whose
   native component code matches the platform's exports:

     pip download --no-deps lfx==0.2.1 && unzip lfx-0.2.1-*.whl lfx/_assets/component_index.json
     .venv/bin/python scripts/import_platform_components.py lfx/_assets/component_index.json --all

3. A flow export containing the components you want (any file name).

    .venv/bin/python scripts/import_platform_components.py platform_components.json
    .venv/bin/python scripts/import_platform_components.py my_flow.json --include "Supabase"
    .venv/bin/python scripts/import_platform_components.py dump.json --list   # what is in it

Writes kb/data/platform_components.json (merged by kb/components.py; harvested
entries always win).
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kb import store  # noqa: E402
from kb.components import FAMILIES, known_types  # noqa: E402
from kb.ingest import build_variant, normalise, variant_hash  # noqa: E402

OUT = store.PLATFORM_PATH


def _norm(name: str) -> str:
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


# Display names from the platform guide's 8 native families.
WANTED = {_norm(n) for names in FAMILIES.values() for n in names}
WANTED_SUBSTR = ("supabase",)


def candidates(blob) -> list[tuple[str, dict]]:
    """(type, node spec) pairs from either supported shape."""
    out: list[tuple[str, dict]] = []
    if isinstance(blob, dict) and isinstance(blob.get("entries"), list):  # lfx component_index.json
        blob = {category: comps for category, comps in blob["entries"]}
    if isinstance(blob, dict) and isinstance(blob.get("data"), dict) and "nodes" in blob["data"]:
        blob = [blob]  # a single flow export
    if isinstance(blob, list):  # flow exports
        for flow in blob:
            for node in (flow.get("data") or {}).get("nodes", []):
                data = node.get("data") or {}
                if data.get("node") and data.get("type"):
                    out.append((data["type"], data["node"]))
    elif isinstance(blob, dict):  # /api/v1/all: {category: {type: node spec}}
        for group in blob.values():
            if isinstance(group, dict):
                for ctype, spec in group.items():
                    if isinstance(spec, dict) and "template" in spec:
                        out.append((ctype, spec))
    return out


def wanted(ctype: str, spec: dict, include: list[str], everything: bool) -> bool:
    if everything:
        return True
    names = {_norm(ctype), _norm(spec.get("display_name", ""))}
    if names & WANTED or names & {_norm(i) for i in include}:
        return True
    return any(sub in n for n in names for sub in WANTED_SUBSTR)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--include", action="append", default=[], help="extra display name to import")
    ap.add_argument("--all", action="store_true", help="import every component in the file")
    ap.add_argument("--list", action="store_true", help="only list what the file contains")
    args = ap.parse_args()

    found = candidates(json.loads(Path(args.file).read_text(encoding="utf-8")))
    if not found:
        sys.exit("No components found: expected /api/v1/all output or a flow export.")
    if args.list:
        for ctype, spec in sorted(found, key=lambda pair: pair[0]):
            print(f"{ctype:<34} {spec.get('display_name')}")
        return

    registry = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    # Types the marketplace flows already supply (the imported file is ignored
    # here, so re-importing refreshes it).
    harvested = set(known_types()) - set(registry)
    added, skipped = [], []
    for ctype, spec in found:
        if ctype in harvested or not wanted(ctype, spec, args.include, args.all):
            skipped.append(ctype)
            continue
        vhash = variant_hash(spec)
        node = {"data": {"type": ctype}, "measured": {"width": 320, "height": 240}}
        variant = build_variant(normalise(spec), node, "platform", vhash)
        entry = registry.setdefault(
            ctype, {"type": ctype, "variants": {}, "default_variant": vhash,
                    "seen_in": ["platform"], "platform": True}
        )
        entry["variants"][vhash] = variant
        added.append(ctype)

    OUT.write_text(json.dumps(registry, indent=1, ensure_ascii=False))
    print(f"imported {len(set(added))} type(s) -> {OUT.relative_to(OUT.parent.parent.parent)}")
    for ctype in sorted(set(added)):
        v = registry[ctype]["variants"][registry[ctype]["default_variant"]]
        print(f"  {ctype:<30} in={[i['field_name'] for i in v['inputs']]} out={[o['name'] for o in v['outputs']]}")
    still = sorted(n for names in FAMILIES.values() for n in names
                   if _norm(n) not in {_norm(c) for c in registry} | {_norm(c) for c in harvested}
                   and not any(_norm(n) == _norm(s.get("display_name", "")) for _, s in found))
    if still:
        print(f"\nnot in this file ({len(still)}): {', '.join(still)}")


if __name__ == "__main__":
    main()
