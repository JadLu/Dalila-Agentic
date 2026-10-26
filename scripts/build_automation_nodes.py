"""Rebuild kb/data/automation_nodes.json from automation exports on disk.

The automation builder learns node shapes (category, ports, size, parameter keys
and safe example values) from trusted published workflows. This file is the
frozen baseline under them, so the builder knows the real parameter shapes even
before the marketplace supplies any: shapes only, never a flow, never code, with
credentials and the author's own targets (sheet ids, hosts, channels) removed by
kb.automation.harvest. Published flows override it per node.

    python scripts/build_automation_nodes.py ../AutomationForDalila/*.json
"""

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from kb import automation  # noqa: E402

OUT = PROJECT_ROOT / "kb" / "data" / "automation_nodes.json"


def main(paths: list[str]) -> int:
    flows = []
    for path in paths:
        export = json.loads(Path(path).read_text(encoding="utf-8"))
        if automation.is_automation_export(export):
            flows.append((Path(path).stem, export))
        else:
            print(f"skipped (not an automation export): {path}")
    if not flows:
        print("no automation export given")
        return 1
    specs, _ = automation.harvest(flows)
    for spec in specs.values():
        spec["seen_in"] = []  # file names of local exports mean nothing to the builder
        if automation.has_secret(spec["params"]):
            raise SystemExit(f"{spec['name']}: a credential survived harvesting; refusing to write")
    OUT.write_text(json.dumps(dict(sorted(specs.items())), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(specs)} node shapes from {len(flows)} export(s) to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
