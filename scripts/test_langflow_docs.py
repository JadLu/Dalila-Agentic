"""Offline checks on the Langflow documentation snapshot and its search.

    python scripts/test_langflow_docs.py

No model calls. Refresh the snapshot with scripts/fetch_langflow_docs.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kb import langflow_docs  # noqa: E402

# query -> a page title that must appear among the top results
CASES = [
    ("route messages by category with an LLM", "Smart Router"),
    ("webhook trigger external event", "Webhook"),
    ("structured output json schema", "Structured Output"),
    ("mcp tools agent", "MCP Tools"),
    ("message history session memory", "Message History"),
    ("parse data into text", "Parser"),
]


def main() -> int:
    failures = 0
    info = langflow_docs.snapshot_info()
    ok = langflow_docs.available()
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  snapshot present: Langflow docs {info.get('version')} ({info.get('fetched_at')})")
    if not ok:
        return 1

    for query, want in CASES:
        pages = [h["page"] for h in langflow_docs.search(query, limit=5)]
        hit = any(want.lower() in p.lower() for p in pages)
        failures += 0 if hit else 1
        print(f"{'PASS' if hit else 'FAIL'}  '{query}' -> {want}  (got {pages[:3]})")

    capped = langflow_docs.search("agent", limit=10)
    per_page = {}
    for h in capped:
        per_page[h["url"]] = per_page.get(h["url"], 0) + 1
    ok = max(per_page.values()) <= 2 and all(len(h["excerpt"]) <= 900 for h in capped)
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  at most 2 chunks per page, excerpts capped")

    ok = langflow_docs.search("zzzz qqqq") == [] and langflow_docs.search("") == []
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  nonsense and empty queries return nothing")

    print("\n" + ("all langflow docs checks passed" if not failures else f"{failures} check(s) failed"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
