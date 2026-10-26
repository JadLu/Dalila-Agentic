"""Where the flows Dalila learns from come from: the marketplace database.

The marketplace (Supabase) holds flow exports in `workflows.json_schema`.
Dalila reads them through its REST API with the **anon key** only, so Row Level
Security decides what is visible: published workflows and public profiles,
nothing else (`api_keys`, `moderation_reports` and drafts return no rows). The
service role key bypasses RLS; this module refuses to run with it.

Each published export is harvested with kb/ingest.py, exactly like the curated
exports used to be, into one snapshot:
- **cards**: a pattern card per published flow (kb/patterns.py), whoever wrote it.
  Cards are text the planner reads as reference, never instructions.
- **registry**: component types and their embedded Python, from *trusted* flows
  only (owner is a verified creator, an admin, or listed in TRUSTED_OWNER_IDS
  here, which needs no write to the marketplace), because the assembler copies
  that code into other users' generated flows. A flow still carrying the
  marketplace's "[REDACTED]" placeholders inside its field definitions cannot be
  rebuilt, so it contributes a card but no components.
- **archetypes**: trusted flows tagged `dalila-reference` (the reference agents).

Two platforms publish here (`workflows.flow_type`): agentic flows (Langflow
exports) and automation workflows (F-Automation exports, kb/automation.py). A
row's platform is read from its JSON, not from flow_type, which authors set by
hand; a mismatch is reported in the status. Automation rows give cards too, and
trusted ones give node shapes and reference IRs (credentials blanked).

The snapshot is cached in memory. Every `FLOW_REFRESH_SECONDS` a cheap query
(slugs, timestamps, owners' trust) decides whether to harvest again, so a newly
published or edited workflow is picked up without a restart. If the database is
unreachable, the last good snapshot keeps serving; with none yet, an empty
*degraded* snapshot does (the Langflow catalog, the generic components and the
frozen automation nodes, no published flows) and every refresh retries, so an
outage or a revoked grant never takes the server down. A bad configuration (no
key, a key that is not anon, plain http) still raises StoreUnavailable.

`use_flows()` pins an in-memory set of flows instead (offline tests).
"""

import base64
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from kb import automation, ingest

log = logging.getLogger(__name__)

PLATFORM_PATH = Path(__file__).resolve().parent / "data" / "platform_components.json"
REFERENCE_TAG = "dalila-reference"
REDACTED = "[REDACTED]"
TRUSTED_ROLES = {"admin"}
FLOW_COLUMNS = "slug,title,description,category,tags,version,updated_at,owner_id,flow_type"


class StoreUnavailable(RuntimeError):
    """No snapshot could be loaded: the builder has nothing to build with."""


@dataclass
class Snapshot:
    registry: dict
    cards: list[dict]
    archetypes: dict
    irs: dict = field(default_factory=dict)  # slug -> IR of each flow that supplied components
    flows: list[dict] = field(default_factory=list)  # per flow: slug, title, platform, trusted, used_for, skipped
    stamp: tuple = ()
    automation_specs: dict = field(default_factory=dict)  # node name -> shape seen in trusted automation flows
    automation_irs: dict = field(default_factory=dict)  # slug -> IR of each trusted automation flow
    degraded: str = ""  # why the marketplace could not be read (empty when it was)


def _setting(name: str) -> str:
    # The marketplace's own .env names (Next.js) are accepted too.
    return (os.getenv(name) or os.getenv(f"NEXT_PUBLIC_{name}") or "").strip()


def _key_role(key: str) -> str:
    """The role a Supabase key acts as: 'anon', 'service_role', … or '' if unknown."""
    if key.startswith("sb_secret_"):
        return "service_role"
    if key.startswith("sb_publishable_"):
        return "anon"
    parts = key.split(".")
    if len(parts) != 3:
        return ""
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except ValueError:
        return ""
    return str(payload.get("role") or "")


def _client() -> tuple[str, dict]:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")  # never overrides the environment
    url, key = _setting("SUPABASE_URL").rstrip("/"), _setting("SUPABASE_ANON_KEY")
    if not url or not key:
        raise StoreUnavailable("SUPABASE_URL and SUPABASE_ANON_KEY are not set")
    if not url.startswith("https://"):
        raise StoreUnavailable("SUPABASE_URL must be https://")
    if _key_role(key) != "anon":
        # A service key would read every table, drafts and api_keys included.
        raise StoreUnavailable("SUPABASE_ANON_KEY is not an anon (publishable) key; refusing to use it")
    return f"{url}/rest/v1/", {"apikey": key, "Authorization": f"Bearer {key}"}


def _get(path: str, params: dict) -> list[dict]:
    base, headers = _client()
    res = httpx.get(base + path, params=params, headers=headers, timeout=30)
    res.raise_for_status()
    return res.json()


def _published(columns: str) -> list[dict]:
    # RLS already limits anon to published rows; the filter says so explicitly.
    return _get("workflows", {"select": columns, "status": "eq.published", "order": "slug"})


def _trusted_owner_ids() -> set[str]:
    """Profiles Dalila trusts on its own authority (TRUSTED_OWNER_IDS, comma-separated)."""
    return {i.strip().lower() for i in os.getenv("TRUSTED_OWNER_IDS", "").split(",") if i.strip()}


def _trust(owner_ids: set[str]) -> dict[str, bool]:
    ids = sorted(i for i in owner_ids if re.fullmatch(r"[0-9a-fA-F-]{36}", i or ""))
    if not ids:
        return {}
    listed = _trusted_owner_ids()
    rows = _get("profiles", {"select": "id,verified_creator,role", "id": f"in.({','.join(ids)})"})
    return {
        r["id"]: bool(r.get("verified_creator")) or r.get("role") in TRUSTED_ROLES or r["id"].lower() in listed
        for r in rows
    }


def _fetch_stamp() -> tuple[tuple, dict[str, bool]]:
    rows = _published("slug,updated_at,owner_id")
    trust = _trust({r["owner_id"] for r in rows})
    stamp = tuple(sorted((r["slug"], r["updated_at"], trust.get(r["owner_id"], False)) for r in rows))
    return stamp, trust


def _fetch_rows(trust: dict[str, bool]) -> list[dict]:
    rows = _published(FLOW_COLUMNS + ",json_schema")
    for r in rows:
        r["trusted"] = trust.get(r["owner_id"], False)
    return rows


def _has_redaction(value) -> bool:
    if isinstance(value, str):
        return value == REDACTED
    if isinstance(value, dict):
        return any(_has_redaction(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_redaction(v) for v in value)
    return False


def _with_extras(registry: dict) -> dict:
    """Harvested types first; the generic components and an imported platform
    catalog only fill types nobody published."""
    from kb.generic_components import frozen_entries

    for ctype, entry in frozen_entries().items():
        registry.setdefault(ctype, entry)
    if PLATFORM_PATH.exists():
        for ctype, entry in json.loads(PLATFORM_PATH.read_text(encoding="utf-8")).items():
            registry.setdefault(ctype, entry)
    return registry


def _declared(row: dict) -> str:
    """The platform the author picked (flow_type), normalised, or ''."""
    value = str(row.get("flow_type") or "").strip().lower()
    if value.startswith("autom"):
        return "automation"
    if value.startswith("agent"):
        return "agentic"
    return ""


def _automation_parts(rows: list[tuple[dict, dict]]) -> tuple[dict, dict, list[dict]]:
    """(node specs, IRs, cards) from the automation rows."""
    from kb.patterns import plain

    trusted = [(r, i) for r, i in rows if r.get("trusted")]
    specs, irs = automation.harvest([(r["slug"], r["json_schema"]) for r, _ in trusted])
    cards = []
    for row, info in rows:
        info["used_for"] = "card+nodes" if row.get("trusted") else "card"
        try:
            ir = irs.get(row["slug"]) or automation.flow_ir(row["json_schema"], row["slug"])
            card = automation.build_card(ir, bool(row.get("trusted")), specs)
        except Exception as exc:  # one odd export must not hide the others
            log.warning("automation flow %s: cannot build a card: %s", row["slug"], exc)
            info["skipped"] = f"card failed: {type(exc).__name__}"
            continue
        if row.get("title"):
            card["name"] = plain(str(row["title"]))[:120]
        if row.get("description"):
            card["description"] = plain(str(row["description"]))[:600]
        cards.append(card)
    return specs, irs, cards


def build(rows: list[dict], stamp: tuple = ()) -> Snapshot:
    """A snapshot from workflow rows ({slug, title, description, tags,
    json_schema, trusted, flow_type})."""
    from kb.patterns import build_card, plain

    usable, automated, report = [], [], []
    for row in rows:
        info = {"slug": row["slug"], "title": row.get("title"), "trusted": bool(row.get("trusted"))}
        report.append(info)
        declared = _declared(row)
        if automation.is_automation_export(row["json_schema"]):
            info["platform"] = "automation"
            automated.append((row, info))
        else:
            try:
                ingest.flow_data(row["json_schema"])
            except (ValueError, TypeError, AttributeError) as exc:
                info["skipped"] = f"not an ABA Fusion export ({exc})"
                continue
            info["platform"] = "agentic"
            usable.append((row, info))
        if declared and declared != info["platform"]:
            info["note"] = (f"flow_type is '{row.get('flow_type')}' but the JSON is an {info['platform']} "
                            f"export: used as {info['platform']}")

    components = []
    for row, info in usable:
        if not row.get("trusted"):
            info["used_for"] = "card"
        elif _has_redaction(row["json_schema"]):
            info["used_for"] = "card"
            info["skipped"] = "components: field definitions replaced by [REDACTED]"
        else:
            info["used_for"] = "card+components"
            components.append(row)

    registry, irs = ingest.harvest([(r["slug"], r["json_schema"]) for r in components])
    registry = _with_extras(registry)

    cards = []
    for row, _ in usable:
        ir = irs.get(row["slug"])
        if ir is None:
            try:
                ir = ingest.harvest([(row["slug"], row["json_schema"])])[1][row["slug"]]
            except Exception as exc:  # one odd export must not hide the others
                log.warning("flow %s: cannot harvest a card: %s", row["slug"], exc)
                continue
        card = build_card(ir, registry, source="db")
        if row.get("title"):
            card["name"] = plain(str(row["title"]))[:120]
        if row.get("description"):
            card["description"] = plain(str(row["description"]))[:600]
        card["trusted"] = bool(row.get("trusted"))
        cards.append(card)

    archetypes = {
        r["slug"]: irs[r["slug"]] for r in components if REFERENCE_TAG in (r.get("tags") or [])
    }
    auto_specs, auto_irs, auto_cards = _automation_parts(automated)
    return Snapshot(registry=registry, cards=cards + auto_cards, archetypes=archetypes, irs=irs,
                    flows=report, stamp=stamp, automation_specs=auto_specs, automation_irs=auto_irs)


_lock = threading.Lock()
_snapshot: Snapshot | None = None
_pinned: Snapshot | None = None
_checked = 0.0


def _refresh_seconds() -> float:
    return float(os.getenv("FLOW_REFRESH_SECONDS", "60"))


def snapshot() -> Snapshot:
    """The current snapshot, refreshed from the database when it has changed."""
    global _snapshot, _checked
    if _pinned is not None:
        return _pinned
    if _snapshot is not None and time.monotonic() - _checked < _refresh_seconds():
        return _snapshot
    with _lock:
        if _snapshot is not None and time.monotonic() - _checked < _refresh_seconds():
            return _snapshot
        try:
            stamp, trust = _fetch_stamp()
            if _snapshot is None or stamp != _snapshot.stamp:
                _snapshot = build(_fetch_rows(trust), stamp)
                log.info("flow store: %s", summary(_snapshot))
        except StoreUnavailable:
            if _snapshot is None:
                raise  # misconfigured (no key, not an anon key): never run on it
            log.warning("flow store misconfigured, serving the cached flows")
        except Exception as exc:
            reason = _failure(exc)
            if _snapshot is None or _snapshot.degraded:
                if _snapshot is None:
                    log.error("flow store: cannot read the marketplace (%s); serving without published flows "
                              "and retrying every %ss", reason, _refresh_seconds())
                _snapshot = build([], stamp=("unavailable",))
                _snapshot.degraded = reason
            else:
                log.warning("flow store refresh failed, serving the cached flows: %s", reason)
        _checked = time.monotonic()
        return _snapshot


def _failure(exc: Exception) -> str:
    """A short, secret-free reason for a failed read (shown in the status)."""
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            detail = exc.response.json().get("message") or ""
        except ValueError:
            detail = ""
        return f"HTTP {exc.response.status_code} {detail}".strip()
    return type(exc).__name__


def use_flows(rows: list[dict] | None) -> None:
    """Pin an in-memory set of flows (tests); None goes back to the database."""
    global _pinned
    _pinned = build(rows) if rows is not None else None


def summary(snap: Snapshot | None = None) -> dict:
    snap = snap or snapshot()
    return {
        "flows": len(snap.flows),
        "trusted": sum(f["trusted"] for f in snap.flows),
        "cards": len(snap.cards),
        "component_types": len(snap.registry),
        "archetypes": len(snap.archetypes),
        "agentic_flows": sum(f.get("platform") == "agentic" for f in snap.flows),
        "automation_flows": sum(f.get("platform") == "automation" for f in snap.flows),
        "automation_node_types": len(snap.automation_specs),
        "skipped": [f"{f['slug']}: {f['skipped']}" for f in snap.flows if f.get("skipped")],
        "notes": [f"{f['slug']}: {f['note']}" for f in snap.flows if f.get("note")],
        **({"degraded": f"marketplace unreadable ({snap.degraded}); no published flows in use"}
           if snap.degraded else {}),
    }
