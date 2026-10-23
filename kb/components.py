"""Tier 1: exact-match component registry harvested from real platform exports.

A component `type` can have several distinct implementations (`variants`), keyed
by code hash — the reference flows each ship their own `RequestParser` and
`OrchestratorCallback`. Lookups describe the default variant and say when
others exist.

Variants carry up to ~74KB of embedded Python, so these helpers return compact
summaries. Only the assembler touches raw templates, via `get_template`.
"""

import json
from functools import lru_cache
from pathlib import Path

REGISTRY_PATH = Path(__file__).resolve().parent / "data" / "registry.json"

# Component families from the platform guide. Display names are authoritative;
# a family entry only becomes buildable once a real export supplies its schema.
FAMILIES: dict[str, list[str]] = {
    "Input & Output": ["Chat Input", "Chat Output", "Text Input", "Text Output", "Webhook"],
    "Data Sources": ["API Request", "Fusion Knowledge", "FusionDB", "Mock Data", "SQL Database"],
    "Models & Agents": [
        "Language Model", "Prompt Template", "Agent", "Embedding Model",
        "MCP Tools", "Message History",
    ],
    "LLM Operations": [
        "Batch Run", "LLM Selector", "Smart Router", "Smart Transform", "Structured Output",
    ],
    "Files": ["Directory", "Fusion Knowledge", "Read File", "Write File"],
    "Processing": [
        "Data Operations", "DataFrame Operations", "DataFrame to Toolset",
        "Dynamic Create Data", "Parser", "Split Text", "Type Convert",
    ],
    "Flow Control": ["If-Else", "Listen", "Loop", "Notify", "Run Flow"],
    "Utilities": ["Calculator", "Current Date", "Python Interpreter"],
}


@lru_cache(maxsize=1)
def _registry() -> dict:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def known_types() -> list[str]:
    return sorted(_registry())


def resolve(type_name: str) -> dict | None:
    """Registry entry for a type: exact match, then case-insensitive fallback."""
    reg = _registry()
    if type_name in reg:
        return reg[type_name]
    needle = type_name.strip().lower().replace(" ", "")
    for entry in reg.values():
        default = entry["variants"][entry["default_variant"]]
        if needle in (
            entry["type"].lower(),
            default["display_name"].lower().replace(" ", ""),
        ):
            return entry
    return None


def get_template(type_name: str, variant: str | None = None) -> dict:
    """Raw variant (template + raw_node) for assembly. Never hand this to an LLM."""
    entry = _registry().get(type_name)
    if entry is None:
        raise KeyError(f"unknown component type: {type_name}")
    vhash = variant or entry["default_variant"]
    if vhash not in entry["variants"]:
        raise KeyError(
            f"{type_name} has no variant {vhash} "
            f"(known: {sorted(entry['variants'])})"
        )
    return entry["variants"][vhash]


def summarize(entry: dict, variant: str | None = None) -> dict:
    vhash = variant or entry["default_variant"]
    v = entry["variants"][vhash]
    out = {
        "type": entry["type"],
        "display_name": v["display_name"],
        "kind": "custom" if v["is_custom"] else "native",
        "description": v["description"],
        "base_classes": v["base_classes"],
        "inputs": v["inputs"],
        "outputs": v["outputs"],
        "params": [p for p in v["params"] if not p["advanced"]],
        "variant": vhash,
        "seen_in": v["seen_in"],
    }
    if len(entry["variants"]) > 1:
        out["other_variants"] = [
            {"variant": h, "module": o["module"], "seen_in": o["seen_in"]}
            for h, o in entry["variants"].items()
            if h != vhash
        ]
        out["variant_note"] = (
            f"{entry['type']} has {len(entry['variants'])} implementations. "
            "Pin one via the node's 'variant' field, or the default is used."
        )
    return out


def lookup_component(type_name: str, variant: str | None = None) -> dict | None:
    entry = resolve(type_name)
    return summarize(entry, variant) if entry else None


def search_components(query: str, limit: int = 8) -> list[dict]:
    q = query.strip().lower()
    scored = []
    for entry in _registry().values():
        v = entry["variants"][entry["default_variant"]]
        haystack = (
            f"{entry['type']} {v['display_name']} {v['module'] or ''} {v['description']}"
        ).lower()
        score = sum(tok in haystack for tok in q.split())
        if score:
            scored.append((score, entry))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["type"]))
    return [summarize(entry) for _, entry in scored[:limit]]


def _default(entry: dict) -> dict:
    return entry["variants"][entry["default_variant"]]


def components_producing(data_type: str) -> list[str]:
    return sorted(
        entry["type"]
        for entry in _registry().values()
        if any(data_type in o["types"] for o in _default(entry)["outputs"])
    )


def components_accepting(data_type: str) -> list[str]:
    return sorted(
        entry["type"]
        for entry in _registry().values()
        if any(data_type in i["accepts"] for i in _default(entry)["inputs"])
    )


# Parts of the three reference agents whose behaviour is fixed in their Python
# (BPMN extraction, "exactly 5 recommendations", the PDF report). A prompt param
# cannot change what they do, so the matcher is told to use them only for
# requests that are actually about process modelling, analysis or that report.
DOMAIN_SPECIFIC = {
    "ProcessExtractor", "ProcessValidator", "BpmnBuilder", "ResponseEnvelope",
    "ProcessAnalyst", "AnalysisValidator", "AnalystResponseEnvelope",
    "ImageError", "SecretaryResponseEnvelope",
}


def port_table() -> str:
    """Dense, promptable wiring table for every buildable component."""
    lines = []
    for ctype, entry in sorted(_registry().items()):
        v = _default(entry)
        outs = ", ".join(f"{o['name']}:{'/'.join(o['types'])}" for o in v["outputs"]) or "-"
        ins = (
            ", ".join(
                f"{i['field_name']}:{'/'.join(i['accepts'])}"
                f"{'*' if i['required'] else ''}{'[list]' if i.get('is_list') else ''}"
                for i in v["inputs"]
            )
            or "-"
        )
        suffix = f"  [{len(entry['variants'])} variants]" if len(entry["variants"]) > 1 else ""
        if ctype in DOMAIN_SPECIFIC:
            suffix += "  [BPMN/report]"
        elif entry.get("generic"):
            suffix += "  [generic]"
        lines.append(f"{ctype}{suffix}\n    in : {ins}\n    out: {outs}")
    return "\n".join(lines)


def catalog_overview() -> dict:
    """Buildable (harvested) types vs. documented-only family names."""
    reg = _registry()
    return {
        "buildable": {
            t: {
                "display_name": _default(e)["display_name"],
                "kind": "custom" if _default(e)["is_custom"] else "native",
                "produces": sorted(
                    {ty for o in _default(e)["outputs"] for ty in o["types"]}
                ),
                "variants": len(e["variants"]),
            }
            for t, e in sorted(reg.items())
        },
        "documented_only": dict(FAMILIES),
        "note": (
            "Only 'buildable' types have a harvested schema and can be emitted. "
            "'documented_only' names come from the platform guide; building one "
            "requires a real flow export containing it."
        ),
    }
