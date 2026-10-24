"""Tier 1: exact-match component registry harvested from real platform exports.

The exports are the marketplace's published workflows (kb/store.py); only
trusted creators' flows contribute components.

A component `type` can have several distinct implementations (`variants`), keyed
by code hash — the reference flows each ship their own `RequestParser` and
`OrchestratorCallback`. Lookups describe the default variant and say when
others exist.

Variants carry up to ~74KB of embedded Python, so these helpers return compact
summaries. Only the assembler touches raw templates, via `get_template`.
"""

import copy
import math
import re

from kb import store
from kb.langflow_docs import _tokenize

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


def _registry() -> dict:
    """Harvested types from the marketplace snapshot, then the generic and any
    imported platform components (kb/store.py builds and refreshes it)."""
    return store.snapshot().registry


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
        # A thread can pin a variant from an older snapshot. The code hash is
        # stable; only the "~signature" suffix appears or goes when another
        # flow publishes the same code with different outputs.
        same_code = [h for h in entry["variants"] if h.split("~")[0] == vhash.split("~")[0]]
        if len(same_code) == 1:
            return entry["variants"][same_code[0]]
        raise KeyError(
            f"{type_name} has no variant {vhash} "
            f"(known: {sorted(entry['variants'])})"
        )
    return entry["variants"][vhash]


def is_router(spec: dict) -> bool:
    template = spec["raw_node"].get("template", {})
    return "routes" in template and any(
        o["name"].startswith("category_") for o in spec["outputs"]
    )


# Tool Mode: the canvas turns a component into a tool for an Agent by replacing
# its outputs with one Toolset output and adding an "Actions" list. Shapes copied
# from real exports (RunFlow, JigsawStackVOCR in tool mode). An empty actions
# list makes the component expose its default actions at run time (lfx
# Component.to_toolkit); the canvas fills the list in when the node is opened.
TOOLSET_OUTPUT = {
    "allows_loop": False, "cache": True, "display_name": "Toolset", "group_outputs": False,
    "hidden": None, "loop_types": None, "method": "to_toolkit", "name": "component_as_tool",
    "options": None, "required_inputs": None, "selected": "Tool", "tool_mode": True,
    "types": ["Tool"], "value": "__UNDEFINED__",
}
TOOLS_METADATA_FIELD = {
    "_input_type": "ToolsInput", "advanced": False, "display_name": "Actions", "dynamic": False,
    "info": "Modify tool names and descriptions to help agents understand when to use each tool.",
    "is_list": True, "list_add_label": "Add More", "name": "tools_metadata", "override_skip": False,
    "placeholder": "", "real_time_refresh": True, "required": False, "show": True,
    "title_case": False, "tool_mode": False, "trace_as_metadata": True,
    "track_in_telemetry": False, "type": "tools", "value": [],
}


def can_be_tool(spec: dict) -> bool:
    """The canvas offers Tool Mode when an input is marked tool_mode."""
    template = spec["raw_node"].get("template", {})
    return is_toolset(spec) or any(isinstance(f, dict) and f.get("tool_mode") for f in template.values())


def is_toolset(spec: dict) -> bool:
    """A variant harvested while already in tool mode."""
    return any(o["name"] == "component_as_tool" for o in spec["outputs"])


def node_outputs(spec: dict, params: dict | None = None,
                 tool_mode: bool = False) -> tuple[list[dict], list[dict]]:
    """(summary, raw) outputs of one node instance.

    Nearly always the template's own. A Smart Router is the exception: on the
    canvas its update_outputs() makes one 'category_N_result' output per row of
    its routes table (plus 'default_result' when Else is enabled), and the canvas
    keeps whatever outputs the stored node lists. So a router built with its own
    routes needs those outputs written out, or every edge from it is dropped.
    Existing outputs are reused as-is where the name matches, so a router whose
    routes are unchanged comes out byte-identical."""
    raw = spec["raw_node"].get("outputs", [])
    if tool_mode and not is_toolset(spec):
        summary = [{"name": "component_as_tool", "display_name": "Toolset", "types": ["Tool"],
                    "method": "to_toolkit"}]
        return summary, [copy.deepcopy(TOOLSET_OUTPUT)]
    if not raw or not is_router(spec):
        return spec["outputs"], raw
    template = spec["raw_node"]["template"]
    routes = (params or {}).get("routes")
    if not isinstance(routes, list):
        routes = (template.get("routes") or {}).get("value") or []
    enable_else = (params or {}).get(
        "enable_else_output", (template.get("enable_else_output") or {}).get("value", False)
    )
    by_name = {o["name"]: o for o in raw}
    wanted = [
        (f"category_{i + 1}_result", (row or {}).get("route_category") or f"Category {i + 1}", "process_case")
        for i, row in enumerate(routes)
    ]
    if enable_else:
        wanted.append(("default_result", "Else", "default_response"))
    raw_out = []
    for name, label, method in wanted:
        out = copy.deepcopy(by_name.get(name, raw[0]))
        out.update({"name": name, "display_name": label, "method": method})
        raw_out.append(out)
    summary = [
        {"name": o["name"], "display_name": o["display_name"],
         "types": o.get("types", ["Message"]), "method": o["method"]}
        for o in raw_out
    ]
    return summary, raw_out


def is_prompt_template(spec: dict) -> bool:
    raw = spec["raw_node"]
    return isinstance(raw.get("custom_fields"), dict) and (
        (raw.get("template", {}).get("template") or {}).get("type") == "prompt"
    )


# {name} is a variable, {{name}} an escaped literal brace (Langflow's rule).
_PROMPT_VAR = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})")


def prompt_variables(text: str) -> list[str]:
    return list(dict.fromkeys(_PROMPT_VAR.findall(text or "")))


def _variable_field(name: str) -> dict:
    """The field the canvas creates for one {variable}, as found in exports."""
    return {
        "advanced": False, "display_name": name, "dynamic": False, "field_type": "str",
        "fileTypes": [], "file_path": "", "info": "", "input_types": ["Message"],
        "list": False, "load_from_db": False, "multiline": True, "name": name,
        "placeholder": "", "required": False, "show": True, "title_case": False,
        "type": "str", "value": "",
    }


def node_inputs(spec: dict, params: dict | None = None) -> tuple[list[dict], dict, list[str]]:
    """(ports, extra raw fields, variable names) of one node instance.

    A Prompt Template gets one input field per {variable} in its 'template'
    text: the canvas builds them when the text is typed, and they are stored
    with the node. The registry keeps the component without them
    (kb.ingest.normalise), so each instance's own variables are added here."""
    if not is_prompt_template(spec):
        return spec["inputs"], {}, []
    text = (params or {}).get("template")
    if text is None:
        text = (spec["raw_node"]["template"].get("template") or {}).get("value", "")
    names = prompt_variables(text)
    fields = {n: _variable_field(n) for n in names if n not in spec["raw_node"]["template"]}
    ports = spec["inputs"] + [
        {"field_name": n, "accepts": ["Message"], "handle_type": "str", "display_name": n,
         "required": False, "is_list": False, "info": ""}
        for n in fields
    ]
    return ports, fields, names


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
    reg = _registry()
    return [summarize(reg[t]) for t in relevant_types(query, limit=limit)]


# --------------------------------------------------------------------------- #
# Relevance. The palette is the whole Langflow catalog (~350 types) plus the
# harvested and generic ones: too many to describe in every prompt. The planner
# sees every name plus a description of the types relevant to the request; the
# matcher sees ports only for the types in play.
# --------------------------------------------------------------------------- #
# Always described: the parts nearly every flow is made of.
CORE_TYPES = (
    "ChatInput", "ChatOutput", "Webhook", "Prompt Template", "LanguageModelComponent",
    "Agent", "LLMStep", "ResultEnvelope", "SmartRouter", "ParserComponent",
    "APIRequest", "TypeConverterComponent", "RunFlow", "File", "SplitText",
)
_relevance: dict = {}


def _stems(text: str) -> set[str]:
    """Tokens with plural and -ing/-ed endings folded ("routes" ~ "route")."""
    out = set()
    for tok in _tokenize(text):
        for suffix in ("ing", "ed", "es", "s"):
            if tok.endswith(suffix) and len(tok) - len(suffix) >= 4:
                tok = tok[: -len(suffix)]
                break
        out.add(tok)
    return out


def is_legacy(entry: dict) -> bool:
    """Deprecated in Langflow itself; kept buildable, ranked last."""
    return bool(_default(entry)["raw_node"].get("legacy"))


def _relevance_index() -> dict:
    reg = _registry()
    if _relevance.get("registry") is not reg:  # rebuilt with each store snapshot
        docs, freq = {}, {}
        for ctype, entry in reg.items():
            v = _default(entry)
            module = " ".join((v.get("module") or "").replace("lfx.components.", "").split("."))
            title = _stems(f"{ctype} {v['display_name']} {module}".replace("_", " "))
            body = _stems(v.get("description") or "") | title
            docs[ctype] = (title, body)
            for tok in body:
                freq[tok] = freq.get(tok, 0) + 1
        names = {}
        for ctype, entry in reg.items():
            label = _default(entry)["display_name"] or ctype
            if len(label) >= 3:
                # "the Gmail component", "Chat Input components", "the Loop node"
                names[ctype] = re.compile(
                    rf"\b(?:{re.escape(label)}|{re.escape(ctype)})\b(?=\s+(?:component|bundle|node)s?\b)", re.I)
        _relevance.update(registry=reg, docs=docs, labels=names,
                          idf={t: math.log(1 + len(reg) / n) for t, n in freq.items()})
    return _relevance


def relevant_types(query: str, limit: int = 30) -> list[str]:
    """Buildable types ranked by rarity-weighted keyword match with the query
    (name and module words count triple); deprecated ones rank lower."""
    idx = _relevance_index()
    terms = _stems(query)
    scored = []
    for ctype, (title, body) in idx["docs"].items():
        score = sum((3 if t in title else 1) * idx["idf"].get(t, 0.0) for t in terms if t in body)
        if score:
            if is_legacy(_registry()[ctype]):
                score *= 0.5
            scored.append((score, ctype))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [ctype for _, ctype in scored[:limit]]


def types_mentioned(texts: list[str]) -> list[str]:
    """Buildable types a documentation text refers to as a component."""
    idx = _relevance_index()
    blob = "\n".join(texts)
    return sorted(ctype for ctype, pattern in idx["labels"].items() if pattern.search(blob))


def catalog_lines(types: list[str]) -> str:
    """One line per type: name, display name, what it does."""
    reg = _registry()
    lines = []
    for ctype in types:
        entry = reg.get(ctype)
        if entry is None:
            continue
        v = _default(entry)
        desc = " ".join((v.get("description") or "").split())[:180]
        tag = " [legacy]" if is_legacy(entry) else ""
        if ctype in DOMAIN_SPECIFIC:
            tag += f" [{DOMAIN_SPECIFIC[ctype]}]"
        lines.append(f"- {ctype} ({v['display_name']}){tag}: {desc}")
    return "\n".join(lines)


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


# Custom components whose behaviour is fixed in their Python (BPMN extraction,
# "exactly 5 recommendations", the PDF report, one team's SAV hybrid search). A
# prompt param cannot change what they do, so the matcher is told to use them
# only for requests that are actually about that domain. Value = port-table tag.
DOMAIN_SPECIFIC = {
    **dict.fromkeys(
        ["ProcessExtractor", "ProcessValidator", "BpmnBuilder", "ResponseEnvelope",
         "ProcessAnalyst", "AnalysisValidator", "AnalystResponseEnvelope",
         "ImageError", "SecretaryResponseEnvelope"],
        "BPMN/report",
    ),
    "HybridSAV": "SAV-policy hybrid search",
}


def _ports(ports: list[dict]) -> str:
    return ", ".join(
        f"{i['field_name']}:{'/'.join(i['accepts'])}"
        f"{'*' if i['required'] else ''}{'[list]' if i.get('is_list') else ''}"
        for i in ports
    ) or "-"


def port_table(types=None) -> str:
    """Dense, promptable wiring table for the given types (default: all)."""
    lines = []
    reg = _registry()
    wanted = set(reg) if types is None else {t for t in types if t in reg}
    for ctype, entry in sorted((t, reg[t]) for t in wanted):
        v = _default(entry)
        ins, outs = _ports(v["inputs"]), (
            ", ".join(f"{o['name']}:{'/'.join(o['types'])}" for o in v["outputs"]) or "-"
        )
        if is_prompt_template(v):
            ins += ", + one <variable>:Message input per {variable} written in 'template'"
        if can_be_tool(v) and not is_toolset(v):
            outs += "  | tool_mode=true: component_as_tool:Tool only (for an Agent's tools)"
        if is_router(v):
            outs = ("category_1_result, category_2_result, ...:Message (one per row of 'routes', "
                    "in order; + default_result when enable_else_output is true)")
        settable = [p["name"] for p in v["params"] if not p["advanced"] and p["name"] != "api_key"]
        suffix = f"  [{len(entry['variants'])} variants]" if len(entry["variants"]) > 1 else ""
        if ctype in DOMAIN_SPECIFIC:
            suffix += f"  [{DOMAIN_SPECIFIC[ctype]}]"
        elif entry.get("generic"):
            suffix += "  [generic]"
        line = f"{ctype}{suffix}\n    in : {ins}\n    out: {outs}"
        variant_outs = {
            h: ", ".join(f"{o['name']}:{'/'.join(o['types'])}" for o in var["outputs"])
            for h, var in entry["variants"].items()
        }
        if len(set(variant_outs.values())) > 1:
            line += "\n    pin a variant for other outputs: " + "; ".join(
                f"variant '{h}' out {o}" for h, o in variant_outs.items() if h != entry["default_variant"]
            )
        if settable:
            line += f"\n    set: {', '.join(settable[:10])}"
        lines.append(line)
    return "\n".join(lines)


def _documented_only(reg: dict) -> dict:
    labels = {re.sub(r"[^a-z0-9]", "", (_default(e)["display_name"] or t).lower()) for t, e in reg.items()}
    labels |= {re.sub(r"[^a-z0-9]", "", t.lower()) for t in reg}
    out = {}
    for family, names in FAMILIES.items():
        missing = [n for n in names if re.sub(r"[^a-z0-9]", "", n.lower()) not in labels]
        if missing:
            out[family] = missing
    return out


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
        "documented_only": _documented_only(reg),
        "note": (
            "'buildable' types have a real node template (published flows, the "
            "generic blocks, the Langflow catalog) and can be emitted. "
            "'documented_only' names appear in the platform guide but have no "
            "template here yet (ABA-specific components such as Fusion Knowledge)."
        ),
    }
