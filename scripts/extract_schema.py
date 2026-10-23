"""Harvest the component registry and flow archetypes from real platform exports.

Important: a component `type` is not a unique implementation. The reference
flows ship three different `RequestParser` bodies and two different
`OrchestratorCallback` modules under the same type name. The registry therefore
stores one entry per type with a *variant* per distinct `code_hash`, and
archetype nodes pin the variant they used, so a rebuild is exact.

Run again whenever new/updated exports land in context/:

    .venv/bin/python scripts/extract_schema.py
"""

import glob
import hashlib
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
CONTEXT_DIR = PROJECT_ROOT / "context"
KB_DATA = PROJECT_ROOT / "kb" / "data"

# Template fields whose value identifies the containing flow, not the
# component. Kept in the template but re-stamped by the assembler.
INSTANCE_FIELDS = {"_frontend_node_flow_id"}


def port_inputs(template: dict) -> list[dict]:
    """Template fields that accept an edge are those declaring input_types."""
    ports = []
    for name, field in template.items():
        if name.startswith("_") or not isinstance(field, dict):
            continue
        if field.get("input_types"):
            ports.append(
                {
                    "field_name": name,
                    "accepts": field["input_types"],
                    "handle_type": field.get("type", "other"),
                    "display_name": field.get("display_name", name),
                    "required": bool(field.get("required", False)),
                    "is_list": bool(field.get("list", False)),
                    "info": (field.get("info") or "")[:160],
                }
            )
    return ports


def params(template: dict) -> list[dict]:
    """Configurable (non-edge) fields the user or agent can set."""
    out = []
    for name, field in template.items():
        if name.startswith("_") or name == "code" or not isinstance(field, dict):
            continue
        if field.get("input_types"):
            continue
        value = field.get("value")
        out.append(
            {
                "name": name,
                "type": field.get("type", "str"),
                "display_name": field.get("display_name", name),
                "required": bool(field.get("required", False)),
                "advanced": bool(field.get("advanced", False)),
                "options": field.get("options") or None,
                "default": value
                if isinstance(value, (str, int, float, bool)) or value is None
                else None,
            }
        )
    return out


def variant_hash(spec: dict) -> str:
    meta = spec.get("metadata") or {}
    if meta.get("code_hash"):
        return meta["code_hash"]
    code = (spec.get("template", {}).get("code") or {}).get("value", "")
    return hashlib.sha256(code.encode("utf-8")).hexdigest()[:12]


def build_variant(spec: dict, node: dict, slug: str, vhash: str) -> dict:
    template = spec.get("template", {})
    module = (spec.get("metadata") or {}).get("module") or ""
    raw_node = {k: v for k, v in spec.items() if k != "template"}
    raw_node["template"] = template
    return {
        "code_hash": vhash,
        "module": module or None,
        # lfx.components.* ships with LangFlow; custom_components.* is
        # platform-specific code that exists only inside these exports.
        "is_custom": not module.startswith("lfx."),
        "display_name": spec.get("display_name", node["data"]["type"]),
        "description": (spec.get("description") or "")[:400],
        "base_classes": spec.get("base_classes", []),
        "icon": spec.get("icon"),
        "lf_version": spec.get("lf_version"),
        "field_order": spec.get("field_order", []),
        "inputs": port_inputs(template),
        "outputs": [
            {
                "name": o["name"],
                "display_name": o.get("display_name", o["name"]),
                "types": o.get("types", []),
                "method": o.get("method"),
            }
            for o in spec.get("outputs", [])
        ],
        "params": params(template),
        "raw_node": raw_node,
        "measured": node.get("measured", {"width": 320, "height": 130}),
        "seen_in": [slug],
    }


def instance_params(spec: dict) -> dict:
    """Configured (non-edge) field values for this specific node instance."""
    out = {}
    for name, field in (spec.get("template") or {}).items():
        if name.startswith("_") or name == "code" or not isinstance(field, dict):
            continue
        if field.get("input_types"):
            continue
        value = field.get("value")
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (str, int, float, bool, list, dict)):
            out[name] = value
    return out


def add_generic(registry: dict) -> None:
    """Register the generic components (kb/generic_components.py). They are not in
    any export, so every registry rebuild has to put them back."""
    from kb.generic_components import generic_node_specs

    for ctype, (spec, measured) in generic_node_specs(registry).items():
        vhash = variant_hash(spec)
        node = {"data": {"type": ctype}, "measured": measured}
        registry[ctype] = {
            "type": ctype,
            "variants": {vhash: build_variant(spec, node, "generic", vhash)},
            "default_variant": vhash,
            "seen_in": ["generic"],
            "generic": True,
        }


def extract() -> tuple[dict, dict]:
    registry: dict[str, dict] = {}
    archetypes: dict[str, dict] = {}

    for path in sorted(glob.glob(str(CONTEXT_DIR / "Agent*.json"))):
        flow = json.load(open(path, encoding="utf-8"))
        data = flow["data"]
        slug = Path(path).stem
        node_variants: dict[str, str] = {}

        for node in data["nodes"]:
            ctype = node["data"]["type"]
            spec = node["data"]["node"]
            vhash = variant_hash(spec)
            node_variants[node["id"]] = vhash

            entry = registry.setdefault(
                ctype,
                {"type": ctype, "variants": {}, "default_variant": vhash, "seen_in": []},
            )
            if slug not in entry["seen_in"]:
                entry["seen_in"].append(slug)

            if vhash in entry["variants"]:
                seen = entry["variants"][vhash]["seen_in"]
                if slug not in seen:
                    seen.append(slug)
            else:
                entry["variants"][vhash] = build_variant(spec, node, slug, vhash)

        archetypes[slug] = {
            "name": flow.get("name", slug),
            "slug": slug,
            "description": flow.get("description", ""),
            "endpoint_name": flow.get("endpoint_name"),
            "tags": flow.get("tags", []),
            "nodes": [
                {
                    "id": n["id"],
                    "type": n["data"]["type"],
                    "variant": node_variants[n["id"]],
                    "display_name": n["data"]["node"].get("display_name"),
                    "show_node": n["data"].get("showNode", True),
                    "selected_output": n["data"].get("selected_output"),
                    "selected": n.get("selected", False),
                    "last_updated": n["data"]["node"].get("last_updated"),
                    "params": instance_params(n["data"]["node"]),
                    "position": n.get("position", {}),
                }
                for n in data["nodes"]
            ],
            "edges": [
                {
                    "source": e["source"],
                    "source_output": e["data"]["sourceHandle"]["name"],
                    "target": e["target"],
                    "target_field": e["data"]["targetHandle"]["fieldName"],
                    "types": e["data"]["sourceHandle"].get("output_types", []),
                }
                for e in data["edges"]
            ],
            "viewport": data.get("viewport", {}),
            "flow_id": flow.get("id"),
            "last_tested_version": flow.get("last_tested_version"),
        }

    # Prefer the most widely reused implementation as each type's default.
    for entry in registry.values():
        entry["default_variant"] = max(
            entry["variants"], key=lambda h: len(entry["variants"][h]["seen_in"])
        )

    add_generic(registry)
    return registry, archetypes


def main() -> None:
    registry, archetypes = extract()
    KB_DATA.mkdir(parents=True, exist_ok=True)
    (KB_DATA / "registry.json").write_text(json.dumps(registry, indent=1, ensure_ascii=False))
    (KB_DATA / "archetypes.json").write_text(json.dumps(archetypes, indent=1, ensure_ascii=False))

    multi = {t: e for t, e in registry.items() if len(e["variants"]) > 1}
    print(f"registry: {len(registry)} types -> kb/data/registry.json")
    for t, entry in sorted(registry.items()):
        v = entry["variants"][entry["default_variant"]]
        kind = "custom" if v["is_custom"] else "native"
        flag = f"  <- {len(entry['variants'])} VARIANTS" if len(entry["variants"]) > 1 else ""
        print(
            f"  {t:<26} {kind:<7} in={len(v['inputs'])} out={len(v['outputs'])} "
            f"params={len(v['params'])} base={v['base_classes']}{flag}"
        )

    if multi:
        print(f"\n{len(multi)} type(s) have divergent implementations across flows:")
        for t, entry in multi.items():
            for h, v in entry["variants"].items():
                mark = "default" if h == entry["default_variant"] else "      "
                print(f"  {t:<24} {h}  {mark}  {v['module']}  seen_in={v['seen_in']}")

    print(f"\narchetypes: {len(archetypes)} flows -> kb/data/archetypes.json")
    for slug, a in archetypes.items():
        print(f"  {slug:<26} {len(a['nodes'])} nodes / {len(a['edges'])} edges")


if __name__ == "__main__":
    main()
