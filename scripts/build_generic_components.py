"""Add (or refresh) the generic components in kb/data/registry.json.

Faster than re-harvesting everything: it keeps the harvested entries as they are
and only replaces the generic ones, cloning their field templates from real
nodes already in the registry.

    .venv/bin/python scripts/build_generic_components.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import extract_schema  # noqa: E402

REGISTRY = extract_schema.KB_DATA / "registry.json"


def main() -> None:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    registry = {t: e for t, e in registry.items() if not e.get("generic")}
    extract_schema.add_generic(registry)
    REGISTRY.write_text(json.dumps(registry, indent=1, ensure_ascii=False))
    for ctype, entry in sorted(registry.items()):
        if entry.get("generic"):
            v = entry["variants"][entry["default_variant"]]
            print(f"{ctype:<16} hash={v['code_hash']} in={[i['field_name'] for i in v['inputs']]} "
                  f"params={[p['name'] for p in v['params']]} out={[o['name'] for o in v['outputs']]}")


if __name__ == "__main__":
    main()
