"""Tier 2: canonical flow templates harvested from the reference agents.

These are the three reference agents. They show the platform's JSON format and
answer questions about how those agents work; the planner never starts a new
flow from them. One is attached to the matcher only when the user explicitly
asks to rebuild or adapt that named agent.
"""

import json
from functools import lru_cache
from pathlib import Path

ARCHETYPES_PATH = Path(__file__).resolve().parent / "data" / "archetypes.json"


@lru_cache(maxsize=1)
def _archetypes() -> dict:
    return json.loads(ARCHETYPES_PATH.read_text(encoding="utf-8"))


def list_archetypes() -> list[dict]:
    """Compact index of available templates."""
    out = []
    for slug, arch in _archetypes().items():
        out.append(
            {
                "slug": slug,
                "name": arch["name"],
                "description": arch["description"][:300],
                "tags": arch["tags"],
                "endpoint_name": arch["endpoint_name"],
                "node_count": len(arch["nodes"]),
                "pipeline": [n["type"] for n in arch["nodes"]],
            }
        )
    return out


def get_archetype(slug: str) -> dict | None:
    """Full template as a ready-to-assemble IR (ids, variants, params, edges)."""
    archetypes = _archetypes()
    arch = archetypes.get(slug)
    if arch is None:
        needle = slug.strip().lower()
        arch = next(
            (
                a
                for a in archetypes.values()
                if needle in a["slug"].lower() or needle in a["name"].lower()
            ),
            None,
        )
    if arch is None:
        return None
    return {
        "slug": arch["slug"],
        "name": arch["name"],
        "description": arch["description"],
        "tags": arch["tags"],
        "endpoint_name": arch["endpoint_name"],
        "nodes": [
            {
                "id": n["id"],
                "type": n["type"],
                "variant": n["variant"],
                "display_name": n["display_name"],
                "show_node": n["show_node"],
                "selected_output": n["selected_output"],
                "params": n["params"],
            }
            for n in arch["nodes"]
        ],
        "edges": arch["edges"],
    }


def search_archetypes(query: str, limit: int = 3) -> list[dict]:
    q = query.strip().lower()
    scored = []
    for arch in _archetypes().values():
        haystack = (
            f"{arch['name']} {arch['description']} {' '.join(arch['tags'])} "
            f"{' '.join(n['type'] for n in arch['nodes'])}"
        ).lower()
        score = sum(tok in haystack for tok in q.split() if len(tok) > 2)
        if score:
            scored.append((score, arch["slug"]))
    scored.sort(key=lambda pair: -pair[0])
    index = {a["slug"]: a for a in list_archetypes()}
    return [index[slug] for _, slug in scored[:limit]]


def describe_pipeline(slug: str) -> dict | None:
    """Stage-by-stage view: what each node does and how data flows."""
    arch = _archetypes().get(slug) or (get_archetype(slug) or {}).get("slug")
    if isinstance(arch, str):
        arch = _archetypes()[arch]
    if not arch:
        return None
    by_id = {n["id"]: n for n in arch["nodes"]}
    return {
        "name": arch["name"],
        "stages": [
            {
                "id": n["id"],
                "type": n["type"],
                "display_name": n["display_name"],
            }
            for n in arch["nodes"]
        ],
        "wiring": [
            f"{e['source']}.{e['source_output']} ({'/'.join(e['types'])}) "
            f"-> {e['target']}.{e['target_field']}"
            for e in arch["edges"]
            if e["source"] in by_id and e["target"] in by_id
        ],
    }
