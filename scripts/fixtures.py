"""The marketplace's published flows as test input.

Dalila has no local copy of its flows: the tests read the same published
workflows the server does (kb/store.py, anon key from .env). Results therefore
follow what is published. A test that needs buildable components stops with
exit code 2 and the reason when the marketplace cannot supply them yet
(unverified owner, "[REDACTED]" field definitions, nothing published).

    import fixtures; fixtures.require_marketplace()
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from kb import ingest, store  # noqa: E402


def rows() -> list[dict]:
    """Published workflow rows, each with its owner's `trusted` flag."""
    _, trust = store._fetch_stamp()
    return store._fetch_rows(trust)


def flows() -> list[tuple[str, dict]]:
    """(slug, export) for every published row that is an ABA Fusion export."""
    out = []
    for row in rows():
        try:
            ingest.flow_data(row["json_schema"])
        except (ValueError, TypeError, AttributeError):
            continue
        out.append((row["slug"], row["json_schema"]))
    return out


def require_marketplace(components: bool = True) -> store.Snapshot:
    """The live snapshot, or exit 2 explaining why the tests cannot run."""
    try:
        snap = store.snapshot()
    except store.StoreUnavailable as exc:
        print(f"[NOT READY] {exc}")
        raise SystemExit(2)
    if snap.degraded:
        print(f"[NOT READY] the marketplace cannot be read: {snap.degraded}")
        raise SystemExit(2)
    if components and not snap.irs:
        print("[NOT READY] no published flow supplies components yet:")
        for f in snap.flows:
            reason = f.get("skipped") or ("card only: owner not verified" if not f["trusted"] else "")
            print(f"    {f['slug']}: {reason}")
        print("  Verify the owner (profiles.verified_creator) and re-save the flows without [REDACTED] fields.")
        raise SystemExit(2)
    return snap
