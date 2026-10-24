"""Turn real platform flow exports into what the builder uses.

One export yields two things:
- component *variants* for the registry: the verbatim node template the
  assembler copies, plus a compact port/param summary for the prompts;
- an *IR* of the flow itself (node ids, types, pinned variants, params, logical
  edges), from which a byte-faithful rebuild and a pattern card are made.

Used by the flow store (kb/store.py, the marketplace's published workflows)
and by the regression tests (scripts/fixtures.py, the same published flows),
so both see exactly the same harvest.

A variant is keyed by the component's code hash. The same code can still be
exported with different outputs (TypeConverter's output-type dropdown, a
component switched to tool mode), which the assembler must not mix up; only
then does the key get a suffix naming the outputs.
"""

import copy
import hashlib
import json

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


def code_hash(spec: dict) -> str:
    meta = spec.get("metadata") or {}
    if meta.get("code_hash"):
        return meta["code_hash"]
    code = (spec.get("template", {}).get("code") or {}).get("value", "")
    return hashlib.sha256(code.encode("utf-8")).hexdigest()[:12]


def dynamic_fields(spec: dict) -> list[str]:
    """Input fields a Prompt Template creates from the {variables} in its text.
    They belong to the instance, not the component (see kb.components.node_inputs)."""
    custom = spec.get("custom_fields")
    names = custom.get("template") if isinstance(custom, dict) else None
    return list(names) if isinstance(names, list) else []


def mirrored_fields(spec: dict) -> list[str]:
    """A Run Flow node copies the inputs of the flow it calls into its own
    template as '<node id>~<field>'. They describe that other flow, and the
    canvas rebuilds them when the user selects the target flow."""
    return [k for k in spec.get("template", {}) if "~" in k]


# Text a flow's author typed into a platform component (lfx.*): its prompt,
# routes, a default message. Left in the registry it would become the default of
# every generated node of that type, so another flow's prompt would run
# wherever the matcher forgot to set one. Custom components keep theirs: their
# defaults are part of the component's design.
INSTANCE_TEXT_FIELDS = {
    "system_prompt", "template", "custom_prompt", "input_value", "system_message", "routes",
}
# What a node points at in its author's deployment, on any component: the flow
# a Run Flow calls, the URL an API Request hits, a vector store's collection
# and directory, a file to load. Kept, a generated flow would call someone
# else's flow or write into their collection. The reply lists them to fill in.
INSTANCE_TARGET_FIELDS = {
    "flow_id_selected", "flow_name_selected", "url_input", "collection_name",
    "persist_directory", "path",
}


def normalise(spec: dict) -> dict:
    """The component as stored in the registry, without what belongs to the
    flow it was harvested from: a Prompt Template's variable fields, a Run Flow's
    mirrored target-flow inputs and, on platform components, the author's text."""
    names, mirrored = dynamic_fields(spec), mirrored_fields(spec)
    native = ((spec.get("metadata") or {}).get("module") or "").startswith("lfx.")
    template = spec.get("template", {})
    authored = [
        k for k in (INSTANCE_TEXT_FIELDS if native else set()) | INSTANCE_TARGET_FIELDS
        if isinstance(template.get(k), dict) and template[k].get("value") not in (None, "", [])
    ]
    if not names and not mirrored and not authored:
        return spec
    spec = copy.deepcopy(spec)
    for name in names + mirrored:
        spec["template"].pop(name, None)
    if names:
        spec["custom_fields"]["template"] = []
    for name in authored:
        spec["template"][name]["value"] = [] if isinstance(spec["template"][name]["value"], list) else ""
    return spec


def output_signature(spec: dict) -> str:
    """What the assembler and linter depend on besides the code: outputs, tool
    mode and the input ports. The same code exported by two platform versions
    can differ here, and those are different variants."""
    spec = normalise(spec)
    names = "+".join(o.get("name", "") for o in spec.get("outputs", []))
    ports = ",".join(
        f"{p['field_name']}:{'/'.join(p['accepts'])}"
        for p in sorted(port_inputs(spec.get("template", {})), key=lambda p: p["field_name"])
    )
    return f"{names}{'|tool' if spec.get('tool_mode') else ''}|{ports}"


def variant_hash(spec: dict) -> str:
    """Key for a single spec seen on its own (a catalog dump): its code hash."""
    return code_hash(spec)


def _split_key(spec: dict) -> str:
    digest = hashlib.sha256(output_signature(spec).encode("utf-8")).hexdigest()[:6]
    return f"{code_hash(spec)}~{digest}"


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
    """Configured field values for this specific node instance. That includes
    fields which could also take an edge (an Agent's system_prompt, a Prompt
    Template variable) but were typed in instead."""
    out = {}
    for name, field in (spec.get("template") or {}).items():
        if name.startswith("_") or name == "code" or not isinstance(field, dict):
            continue
        value = field.get("value")
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (str, int, float, bool, list, dict)):
            out[name] = value
    return out


def flow_data(flow: dict) -> dict:
    """The {nodes, edges, viewport} block of an export, or ValueError."""
    data = flow.get("data") if isinstance(flow, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        raise ValueError("not a flow export: expected an object with data.nodes")
    for node in data["nodes"]:
        if not (node.get("id") and (node.get("data") or {}).get("type")
                and isinstance(node["data"].get("node"), dict)):
            raise ValueError("node without id, data.type or data.node")
    for edge in data.get("edges", []):
        handles = edge.get("data") or {}
        if not (isinstance(handles.get("sourceHandle"), dict)
                and isinstance(handles.get("targetHandle"), dict)):
            raise ValueError("edge without data.sourceHandle / data.targetHandle")
    return data


def flow_ir(flow: dict, slug: str, variant_of: dict[str, str]) -> dict:
    """The export as IR, every node pinned to the variant it was harvested as."""
    data = flow_data(flow)
    return {
        "name": flow.get("name", slug),
        "slug": slug,
        "description": flow.get("description") or "",
        "endpoint_name": flow.get("endpoint_name"),
        "tags": flow.get("tags") or [],
        "nodes": [
            {
                "id": n["id"],
                "type": n["data"]["type"],
                "variant": variant_of[n["id"]],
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
            for e in data.get("edges", [])
        ],
        "viewport": data.get("viewport", {}),
        "flow_id": flow.get("id"),
        "last_tested_version": flow.get("last_tested_version"),
    }


def harvest(flows: list[tuple[str, dict]]) -> tuple[dict, dict]:
    """(registry, irs) for a set of (slug, export) pairs."""
    signatures: dict[tuple[str, str], set[str]] = {}
    for _, flow in flows:
        for node in flow_data(flow)["nodes"]:
            spec = node["data"]["node"]
            key = (node["data"]["type"], code_hash(spec))
            signatures.setdefault(key, set()).add(output_signature(spec))

    def key_of(ctype: str, spec: dict) -> str:
        h = code_hash(spec)
        return _split_key(spec) if len(signatures[(ctype, h)]) > 1 else h

    registry: dict[str, dict] = {}
    irs: dict[str, dict] = {}
    for slug, flow in flows:
        variant_of: dict[str, str] = {}
        for node in flow_data(flow)["nodes"]:
            ctype, spec = node["data"]["type"], node["data"]["node"]
            vhash = key_of(ctype, spec)
            variant_of[node["id"]] = vhash
            entry = registry.setdefault(
                ctype, {"type": ctype, "variants": {}, "default_variant": vhash, "seen_in": []}
            )
            if slug not in entry["seen_in"]:
                entry["seen_in"].append(slug)
            if vhash in entry["variants"]:
                seen = entry["variants"][vhash]["seen_in"]
                if slug not in seen:
                    seen.append(slug)
            else:
                entry["variants"][vhash] = build_variant(normalise(spec), node, slug, vhash)
        irs[slug] = flow_ir(flow, slug, variant_of)

    # Prefer the most widely reused implementation as each type's default.
    for entry in registry.values():
        entry["default_variant"] = max(
            entry["variants"], key=lambda h: len(entry["variants"][h]["seen_in"])
        )
    return registry, irs


def ir_for_assembly(ir: dict) -> dict:
    """The fields of a harvested IR that assemble_flow reads, for a rebuild."""
    return {
        "name": ir["name"],
        "description": ir["description"],
        "endpoint_name": ir["endpoint_name"],
        "id": ir.get("flow_id"),
        "tags": ir["tags"],
        "last_tested_version": ir.get("last_tested_version"),
        "viewport": ir["viewport"],
        "nodes": [{k: v for k, v in n.items() if k != "position"} for n in ir["nodes"]],
        "edges": ir["edges"],
    }


def fingerprint(flow: dict) -> str:
    """Content hash of an export, to recognise the same upload twice."""
    blob = json.dumps(flow_data(flow), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
