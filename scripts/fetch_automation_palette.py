"""Refresh kb/data/automation_palette.json from the automation platform.

The F-Automation editor (stg-orch.abafusion.ai/automation) builds its node
palette from a public file, json/apps/automation/groups.json, served under the
repo tree URL in the page's /config.js. This keeps a snapshot of it: every node
name the canvas knows, with the group and subgroup it is filed under. Node names
are what an export stores in data.name, so the builder can never place a node
the canvas does not have.

    python scripts/fetch_automation_palette.py [--base https://stg-orch.abafusion.ai]
"""

import argparse
import json
import re
import sys
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent.parent / "kb" / "data" / "automation_palette.json"


def tree_url(base: str) -> str:
    config = httpx.get(f"{base}/config.js", timeout=30).text
    found = re.search(r'VITE_REPO_TREE_URL:\s*"([^"]+)"', config)
    return (found.group(1) if found else f"{base}/tree").rstrip("/")


def flatten(groups: list[dict], path: tuple = ()) -> dict[str, str]:
    out: dict[str, str] = {}
    for group in groups:
        here = path + (group["name"],)
        for name in group.get("nodes") or []:
            out.setdefault(name, " / ".join(here))
        out.update({k: v for k, v in flatten(group.get("subgroups") or [], here).items() if k not in out})
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://stg-orch.abafusion.ai")
    args = parser.parse_args()
    url = f"{tree_url(args.base.rstrip('/'))}/json/apps/automation/groups.json"
    res = httpx.get(url, timeout=60)
    res.raise_for_status()
    nodes = flatten(res.json())
    if len(nodes) < 100:
        print(f"refusing to write: only {len(nodes)} nodes in {url}")
        return 1
    OUT.write_text(
        json.dumps({"source": url, "nodes": dict(sorted(nodes.items()))}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(nodes)} node names to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
