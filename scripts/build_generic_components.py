"""Rebuild kb/data/generic_components.json (LLMStep, ResultEnvelope).

Their field templates are cloned from real harvested nodes (`_DONORS` in
kb/generic_components.py: ProcessExtractor, ResponseEnvelope, ChatInput), taken
from the marketplace snapshot: the published reference agents supply them. Run after changing the generic components'
code or fields, then scripts/test_generic.py:

    .venv/bin/python scripts/build_generic_components.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402
from kb.generic_components import _DONORS, GENERIC_PATH, registry_entries  # noqa: E402


def main() -> None:
    donors = {t: e for t, e in fixtures.require_marketplace().registry.items() if not e.get("generic")}
    missing = sorted({ctype for ctype, _ in _DONORS.values()} - set(donors))
    if missing:
        sys.exit(f"donor types not supplied by any trusted published flow: {', '.join(missing)}")
    entries = registry_entries(donors)
    GENERIC_PATH.write_text(json.dumps(entries, indent=1, ensure_ascii=False))
    for ctype, entry in sorted(entries.items()):
        v = entry["variants"][entry["default_variant"]]
        print(f"{ctype:<16} hash={v['code_hash']} in={[i['field_name'] for i in v['inputs']]} "
              f"params={[p['name'] for p in v['params']]} out={[o['name'] for o in v['outputs']]}")


if __name__ == "__main__":
    main()
