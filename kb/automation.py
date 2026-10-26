"""Automation workflows: the second platform Dalila builds for.

ABA Fusion has two canvases:
- **Agentic** (stg-agentic.abafusion.ai/flow/<id>): Langflow flows, built by the
  rest of kb/ (components, assembler, linter).
- **Automation** (stg-orch.abafusion.ai/automation/<id>, "F-Automation"):
  event-driven workflows of triggers, actions and JavaScript. This module.

An automation export is a list holding one graph:
    {"name", "variables", "secrets", "nodes": [...], "connections": [...], ...}
Each node is {"id", "position", "type": <category>, "width", "height",
"data": {"name": <node name>, "label", "inputs", "outputs", "description",
"parameters", ...}}. The node name (`function`, `postgres-action`, ...) picks the
implementation, which lives in the platform, not in the export: unlike a Langflow
export there is no embedded code to copy, only parameters. Connections join an
output handle to an input handle; one into an Agent's `llm`, `tool` or `memory`
handle is an `agentConnection`, every other one is `directed`.

Nodes read earlier results two ways, both by node **label**, so labels are unique
in a graph and are the node ids of the IR here:
- a parameter set to {"$expr": "output", "node": <label>, "outputId": <port>, "path": <field>}
- Function / If-Else code reading `input` (what arrived on the input handle) or
  `outputs?.['<label>']?.success`.

What a node looks like comes from three sources, best first:
1. **harvested**: nodes of trusted published automation flows (kb/store.py),
   over a frozen baseline (kb/data/automation_nodes.json): exact category, ports,
   size and parameter keys. Credentials are blanked here, because the exports
   carry live keys and tokens in plain text.
2. **guide**: the 35 nodes of the FAI Guide (kb/fai_guide.py): category, purpose,
   configuration and pitfalls, but not the parameter keys.
3. **palette**: every node name the canvas knows (kb/data/automation_palette.json,
   1,436 names), with its group. Buildable, but its parameters are set on the
   canvas: the reply lists them as still to configure.
"""

import copy
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from kb import fai_guide

PALETTE_PATH = Path(__file__).resolve().parent / "data" / "automation_palette.json"
NODES_PATH = Path(__file__).resolve().parent / "data" / "automation_nodes.json"

AGENT_HANDLES = {"llm", "tool", "memory"}
TRIGGER_GROUP = "Triggers & Ingress"
# Filed under the trigger group but answering a request, not starting a run.
NOT_TRIGGERS = {"respond-to-webhook", "chat-respond"}
# Nodes whose output handle is not connectable: the end of a branch.
TERMINAL_NODES = {"log", "respond-to-webhook"}
LLM_SUFFIX = "-llm"
MEMORY_NODES = {"memory", "postgres-memory", "redis-memory", "mongodb-memory", "sqlite-memory"}

# Parameter keys holding credentials. Blanked at harvest, never put in a
# template, and listed as still to configure when a generated node leaves them empty.
SECRET_KEY = re.compile(
    r"secret|token|password|passwd|api_?key|credential|private_?key|bearer|session_?key", re.I
)
# Parameter keys that point at the author's own resources (their sheet, their
# database, their channel). Kept in a flow's own IR, never offered as defaults.
TARGET_KEY = re.compile(
    r"^(spreadsheetId|documentId|documentTitle|folderId|formId|fileId|host|user|username|database|"
    r"tableName|port|channel|channelId|messageChannelId|clientId|redirectUri|to|cc|bcc|url|"
    r"brokerUrl|broker|topic|topics|path|webhookUrl|connection|connectionString|bucket|"
    r"chatId|guildId|userId|email|range)$"
)
# The marketplace's stand-in for a value it hid.
REDACTED = "[REDACTED]"
# Where a node keeps the logic it runs with (the business-logic gate).
LOGIC_FIELDS = ("systemPrompt", "code", "condition")


# --------------------------------------------------------------------------- #
# Export format
# --------------------------------------------------------------------------- #
def graph_of(export) -> dict:
    """The graph of an automation export (a list of one graph, or the graph
    itself), or ValueError."""
    graph = export[0] if isinstance(export, list) and len(export) == 1 else export
    if not isinstance(graph, dict):
        raise ValueError("not an automation export: expected a graph object")
    nodes, connections = graph.get("nodes"), graph.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, list):
        raise ValueError("not an automation export: expected nodes and connections")
    for node in nodes:
        data = node.get("data") if isinstance(node, dict) else None
        if not (node.get("id") and isinstance(data, dict) and isinstance(data.get("name"), str)):
            raise ValueError("automation node without id or data.name")
    return graph


def is_automation_export(export) -> bool:
    try:
        graph_of(export)
        return True
    except (ValueError, TypeError, AttributeError, KeyError):
        return False


def blank_secrets(value, key: str = ""):
    """A copy of a parameter value with every credential emptied."""
    if isinstance(value, dict):
        if "$expr" in value:
            return copy.deepcopy(value)
        out = {}
        for k, v in value.items():
            # An auth block's own value is its secret: {"type": "header", "value": "..."}.
            if key.lower() == "auth" and k != "type":
                out[k] = "" if isinstance(v, str) else blank_secrets(v, k)
            else:
                out[k] = blank_secrets(v, k)
        return out
    if isinstance(value, list):
        return [blank_secrets(v, key) for v in value]
    if isinstance(value, str) and (SECRET_KEY.search(key) or value == REDACTED):
        return ""
    return value


def has_secret(value, key: str = "") -> bool:
    """Whether a parameter value still carries a credential."""
    if isinstance(value, dict):
        if "$expr" in value:
            return False
        return any(has_secret(v, k) for k, v in value.items())
    if isinstance(value, list):
        return any(has_secret(v, key) for v in value)
    return isinstance(value, str) and bool(value.strip()) and bool(SECRET_KEY.search(key))


# --------------------------------------------------------------------------- #
# Harvest
# --------------------------------------------------------------------------- #
def _ports(block) -> list[str]:
    return list(block.keys()) if isinstance(block, dict) else []


def flow_ir(export, slug: str) -> dict:
    """An automation export as IR: nodes by label, edges by label, credentials
    blanked. Connections to nodes that are not in the graph are dropped
    (the canvas keeps them after a node is deleted)."""
    graph = graph_of(export)
    label_of, nodes, seen = {}, [], set()
    for node in graph["nodes"]:
        data = node["data"]
        label = str(data.get("label") or data["name"])
        base, n = label, 2
        while label in seen:  # duplicate labels: keep the IR addressable
            label, n = f"{base} ({n})", n + 1
        seen.add(label)
        label_of[node["id"]] = label
        nodes.append({
            "id": label,
            "type": data["name"],
            "description": data.get("description") or "",
            "params": blank_secrets(data.get("parameters") or {}),
        })
    edges = []
    for c in graph["connections"]:
        if c.get("source") in label_of and c.get("target") in label_of:
            edges.append({
                "source": label_of[c["source"]], "source_output": c.get("sourceHandle") or "success",
                "target": label_of[c["target"]], "target_field": c.get("targetHandle") or "input",
            })
    return {"platform": "automation", "name": graph.get("name") or slug, "slug": slug,
            "description": graph.get("description") or "", "nodes": nodes, "edges": edges}


# Message text an author typed: their content, never a default.
CONTENT_KEY = re.compile(r"^(text|html|subject|body|message|content|title|caption|description)$", re.I)


def _example(key: str, value):
    """A parameter value worth showing as an example, or None."""
    if SECRET_KEY.search(key) or TARGET_KEY.match(key):
        return None
    if isinstance(value, str) and CONTENT_KEY.match(key):
        return None
    if isinstance(value, dict) and "$expr" in value:
        return {"$expr": "output", "node": "<label>", "outputId": value.get("outputId", "success"),
                **({"path": "<field>"} if "path" in value else {})}
    if isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str) and 0 < len(value) <= 40 and "\n" not in value:
        return value
    if isinstance(value, dict) and len(json.dumps(value)) <= 160:
        value = blank_secrets(value, key)
        return {k: _example(k, v) if isinstance(v, dict) else v for k, v in value.items()}
    return None


def harvest(flows: list[tuple[str, object]]) -> tuple[dict, dict]:
    """(node specs by node name, IR by slug) from automation exports."""
    specs: dict[str, dict] = {}
    irs = {}
    for slug, export in flows:
        graph = graph_of(export)
        irs[slug] = flow_ir(export, slug)
        for node in graph["nodes"]:
            data = node["data"]
            name = data["name"]
            spec = specs.setdefault(name, {
                "name": name, "category": node.get("type") or "action",
                "inputs": [], "outputs": [], "width": node.get("width") or 64,
                "height": node.get("height") or 64, "description": data.get("description") or "",
                "params": {}, "seen_in": [], "drag_handle": node.get("dragHandle"),
                "output_meta": {},
            })
            for port in _ports(data.get("inputs")):
                if port not in spec["inputs"]:
                    spec["inputs"].append(port)
            for port, meta in (data.get("outputs") or {}).items():
                if port not in spec["outputs"]:
                    spec["outputs"].append(port)
                if isinstance(meta, dict) and meta.get("isConnectable") is False:
                    spec["output_meta"][port] = {"isConnectable": False}
            for key, value in (data.get("parameters") or {}).items():
                example = _example(key, value)
                if key not in spec["params"] or (spec["params"][key] is None and example is not None):
                    spec["params"][key] = example
            if slug not in spec["seen_in"]:
                spec["seen_in"].append(slug)
    return specs, irs


# --------------------------------------------------------------------------- #
# Node catalog
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def palette() -> dict[str, str]:
    """Every node name the automation canvas knows -> 'Group / Subgroup'."""
    if not PALETTE_PATH.exists():
        return {}
    return json.loads(PALETTE_PATH.read_text(encoding="utf-8"))["nodes"]


@lru_cache(maxsize=1)
def _frozen() -> dict[str, dict]:
    """Node shapes frozen in kb/data/automation_nodes.json
    (scripts/build_automation_nodes.py), the baseline under the published ones."""
    return json.loads(NODES_PATH.read_text(encoding="utf-8")) if NODES_PATH.exists() else {}


def _harvested() -> dict[str, dict]:
    from kb import store

    try:
        published = store.snapshot().automation_specs
    except store.StoreUnavailable:
        published = {}
    return {**_frozen(), **published}


def _default_spec(name: str) -> dict:
    """Shape of a node no published flow shows: the guide's category, else the
    palette group; ports follow the canvas' conventions."""
    guide = fai_guide.node(name)
    group = palette().get(name, "")
    if guide:
        category = guide["category"]
    elif name.endswith(LLM_SUFFIX):
        category = "agent-llm"
    elif group.startswith(TRIGGER_GROUP) and name not in NOT_TRIGGERS:
        category = "trigger"
    else:
        category = "action"
    trigger = category == "trigger"
    outputs = ["true", "false"] if name == "if-else" else ["success", "error"]
    inputs = [] if trigger else (["input1", "input2"] if name == "merge" else ["input"])
    if name == "loop":
        inputs, outputs = ["input", "next"], ["loop", "done", "error"]
    if name in TERMINAL_NODES:
        outputs = ["success"]
    big = category == "agent"
    return {
        "name": name, "category": category, "inputs": inputs, "outputs": outputs,
        "width": 96 if big else (256 if name == "log" else 64),
        "height": 96 if big else (100 if name == "log" else 64),
        "description": guide["goal"] if guide else "", "params": {}, "seen_in": [],
        "drag_handle": ".drag-handle__custom" if name == "log" else None,
        "output_meta": {p: {"isConnectable": False} for p in outputs} if name in TERMINAL_NODES else {},
    }


def spec(name: str, harvested_specs: dict | None = None) -> dict | None:
    """What is known about a node name, or None when the canvas has no such node.
    `harvested_specs` replaces the store's while the store itself is building."""
    harvested = (_harvested() if harvested_specs is None else harvested_specs).get(name)
    if harvested is None and name not in palette() and not fai_guide.node(name):
        return None
    out = copy.deepcopy(harvested) if harvested else _default_spec(name)
    if name in TERMINAL_NODES:  # whatever an export says, these end a branch
        out["output_meta"] = {p: {"isConnectable": False} for p in out["outputs"]}
    guide = fai_guide.node(name)
    out["documented"] = guide["title"] if guide else None
    out["guide_config"] = [k for k, _ in guide["config"]] if guide else []
    out["group"] = palette().get(name, "")
    out["source"] = "flows" if harvested else ("guide" if guide else "palette")
    return out


def known_types() -> list[str]:
    """The node names worth naming to a model: documented or seen in real flows.
    Any other palette name is buildable too, on request."""
    return sorted(set(fai_guide.nodes()) | set(_harvested()))


def is_llm(name: str) -> bool:
    s = spec(name)
    return bool(s and s["category"] == "agent-llm")


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if len(t) > 2}


def relevant_palette(query: str, limit: int = 20) -> list[str]:
    """Undocumented palette nodes whose name or group matches the request (a
    Telegram, Notion or Stripe step the guide does not cover)."""
    terms = _tokens(query)
    known = set(known_types())
    scored = []
    for name, group in palette().items():
        if name in known:
            continue
        name_hits = len(terms & _tokens(name))
        if name_hits:
            scored.append((name_hits * 3 + len(terms & _tokens(group)), name))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [name for _, name in scored[:limit]]


def catalog_lines(names: list[str]) -> str:
    """One line per node for the planner."""
    lines = []
    for name in names:
        s = spec(name)
        if not s:
            continue
        guide = fai_guide.node(name)
        what = guide["goal"] if guide else (s["description"] or s["group"])
        tags = []
        if guide:
            tags.append(f"guide #{guide['number']:02d}")
        if s["seen_in"]:
            tags.append(f"in {len(s['seen_in'])} published flow(s)")
        if not guide and not s["seen_in"]:
            tags.append("undocumented")
        lines.append(f"- {name} [{s['category']}; {', '.join(tags)}]: {what}")
    return "\n".join(lines)


def port_table(names) -> str:
    """Ports and parameters of each node, for the matcher."""
    rows = []
    for name in sorted(set(names)):
        s = spec(name)
        if not s:
            continue
        outs = list(s["outputs"])
        if s["category"] == "agent-llm":
            outs = ["llm (-> an agent's 'llm')"]
        ins = list(s["inputs"]) + (["llm", "tool", "memory"] if s["category"] == "agent" else [])
        line = f"{name} [{s['category']}] in: {', '.join(ins) or '-'} / out: {', '.join(outs) or '-'}"
        params = {k: v for k, v in s["params"].items()}
        if params:
            shown = ", ".join(
                f"{k}={json.dumps(v, ensure_ascii=False)}" if v is not None else k for k, v in params.items()
            )
            line += f"\n    params (from real flows): {shown}"
        elif s["guide_config"]:
            line += (f"\n    params: not shown in any published flow; the guide lists "
                     f"{', '.join(s['guide_config'])} (set on the canvas)")
        else:
            line += "\n    params: unknown (set on the canvas)"
        if not s["documented"] and not s["seen_in"]:
            line += "\n    [undocumented node: use only when no documented node does the job]"
        rows.append(line)
    return "\n".join(rows)


# --------------------------------------------------------------------------- #
# Assembly: IR -> export
# --------------------------------------------------------------------------- #
def _layer_nodes(node_ids: list[str], edges: list[dict]) -> dict[str, int]:
    # Imported late: kb.assembler -> kb.components -> kb.store imports this module.
    from kb.assembler import _layer_nodes as layer

    return layer(node_ids, edges)


def _node_id(flow: str, label: str) -> str:
    """A 24-character lowercase id like the canvas' own, stable for a given
    flow and label so a rebuild produces the same export."""
    digest = int(hashlib.sha256(f"{flow}\x00{label}".encode()).hexdigest(), 16)
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = []
    for _ in range(24):
        digest, r = divmod(digest, 36)
        out.append(alphabet[r])
    return "".join(out)


def _is_agent_edge(e: dict, kinds: dict[str, str]) -> bool:
    return (e["target_field"] in AGENT_HANDLES and kinds.get(e["target"]) == "agent") or e["source_output"] == "tool"


def assemble(ir: dict) -> dict:
    """The export graph (what the canvas imports, inside a one-item list)."""
    flow = ir.get("name") or "Automation"
    specs = {}
    for n in ir.get("nodes", []):
        s = spec(n["type"])
        if s is None:
            raise ValueError(f"unknown automation node '{n['type']}' ({n['id']})")
        specs[n["id"]] = s
    kinds = {nid: s["category"] for nid, s in specs.items()}
    ids = {n["id"]: _node_id(flow, n["id"]) for n in ir.get("nodes", [])}

    # Lay out left to right without the loop's back edge (body -> loop.next) and
    # the providers feeding an agent, which sit below it.
    flow_edges = [e for e in ir.get("edges", [])
                  if e["target_field"] != "next" and not _is_agent_edge(e, kinds)]
    layers = _layer_nodes(list(ids), flow_edges)
    rows: dict[int, int] = {}
    nodes = []
    for n in ir.get("nodes", []):
        s = specs[n["id"]]
        layer = layers.get(n["id"], 0)
        if s["category"] in ("agent-llm",) or n["type"] in MEMORY_NODES:
            consumer = next((e["target"] for e in ir.get("edges", []) if e["source"] == n["id"]), None)
            layer = layers.get(consumer, layer)
            position = {"x": 250 * layer, "y": 250 + 180 * rows.get(layer, 0) + 220}
        else:
            position = {"x": 250 * layer, "y": 250 + 180 * rows.get(layer, 0)}
        rows[layer] = rows.get(layer, 0) + 1
        node = {
            "id": ids[n["id"]],
            "position": position,
            "type": s["category"],
            "width": s["width"],
            "height": s["height"],
        }
        if s.get("drag_handle"):
            node["dragHandle"] = s["drag_handle"]
        node["data"] = {
            "name": n["type"],
            "label": n["id"],
            "inputs": {p: {"label": p[:1].upper() + p[1:]} for p in s["inputs"]},
            "outputs": {
                p: {"label": p[:1].upper() + p[1:], **s["output_meta"].get(p, {})} for p in s["outputs"]
            },
            "description": n.get("description") or s["description"],
            "showRunningStatus": s["category"] not in ("trigger", "display"),
            "parameters": copy.deepcopy(n.get("params") or {}),
            "_morphing": False,
        }
        node["selected"] = False
        nodes.append(node)

    connections = []
    for e in ir.get("edges", []):
        src, tgt = ids[e["source"]], ids[e["target"]]
        connections.append({
            "source": src, "sourceHandle": e["source_output"],
            "target": tgt, "targetHandle": e["target_field"],
            "type": "agentConnection" if _is_agent_edge(e, kinds) else "directed",
            "id": f"xy-edge__{src}{e['source_output']}-{tgt}{e['target_field']}",
            "data": {"isAnimated": False},
        })
    return {"name": flow, "variables": {}, "secrets": {}, "nodes": nodes, "connections": connections}


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
_OUTPUTS_REF = re.compile(r"""outputs\??\.?\[\s*['"]([^'"]+)['"]\s*\]|outputs\??\.([A-Za-z_$][\w$]*)""")


def _issue(severity: str, code: str, message: str, **where) -> dict:
    return {"severity": severity, "code": code, "message": message, **where}


def _exprs(value, found: list):
    if isinstance(value, dict):
        if value.get("$expr") == "output":
            found.append(value)
        for v in value.values():
            _exprs(v, found)
    elif isinstance(value, list):
        for v in value:
            _exprs(v, found)


def lint(ir: dict) -> dict:
    """Validation rules for an automation IR."""
    issues = []
    nodes = ir.get("nodes") or []
    edges = ir.get("edges") or []
    if not nodes:
        return _result([_issue("error", "empty_flow", "The workflow has no nodes.")])

    specs, labels = {}, set()
    for n in nodes:
        if n["id"] in labels:
            issues.append(_issue("error", "duplicate_label",
                                 f"Two nodes are labelled '{n['id']}': labels must be unique, "
                                 "other nodes refer to them by label.", node=n["id"]))
        labels.add(n["id"])
        s = spec(n["type"])
        if s is None:
            issues.append(_issue("error", "unknown_node_type",
                                 f"'{n['type']}' ({n['id']}) is not a node of the automation canvas.", node=n["id"]))
            continue
        specs[n["id"]] = s
        if s["source"] == "palette":
            issues.append(_issue("warning", "undocumented_node",
                                 f"{n['id']} uses '{n['type']}', which neither the FAI guide nor a published "
                                 "flow covers: check its parameters on the canvas.", node=n["id"]))

    kinds = {nid: s["category"] for nid, s in specs.items()}
    triggers = [nid for nid, k in kinds.items() if k == "trigger"]
    if specs and not triggers:
        issues.append(_issue("error", "no_trigger",
                             "Every workflow starts with a trigger node (manual-trigger, cron, interval, "
                             "webhook, or an event trigger)."))

    incoming: dict[str, list[dict]] = {}
    for e in edges:
        for end in ("source", "target"):
            if e[end] not in labels:
                issues.append(_issue("error", "unknown_node", f"Edge refers to a missing node '{e[end]}'."))
        if e["source"] not in specs or e["target"] not in specs:
            continue
        src, tgt = specs[e["source"]], specs[e["target"]]
        agent_edge = _is_agent_edge(e, kinds)
        if agent_edge:
            if kinds[e["target"]] != "agent":
                issues.append(_issue("error", "unknown_input",
                                     f"Only an Agent has an '{e['target_field']}' handle ({e['target']}).",
                                     node=e["target"]))
            elif e["target_field"] == "llm" and src["category"] != "agent-llm":
                issues.append(_issue("error", "type_mismatch",
                                     f"{e['source']} is not an LLM provider node; an Agent's 'llm' takes "
                                     "openai-llm, google-llm or another *-llm node.", node=e["target"]))
            elif e["target_field"] == "llm" and e["source_output"] != "llm":
                issues.append(_issue("error", "unknown_output",
                                     f"Wire {e['source']}.llm (not .{e['source_output']}) into {e['target']}.llm.",
                                     node=e["source"]))
            elif e["target_field"] == "tool":
                issues.append(_issue("warning", "tool_unverified",
                                     f"{e['source']} is wired as a tool of {e['target']}: no published flow shows "
                                     "agent tools yet, check the wiring on the canvas.", node=e["target"]))
        else:
            if src["category"] == "agent-llm":
                issues.append(_issue("error", "llm_as_step",
                                     f"{e['source']} is an LLM provider: wire its 'llm' handle into an Agent's "
                                     "'llm', and put the processing in the Agent.", node=e["source"]))
            elif e["source_output"] not in src["outputs"]:
                issues.append(_issue("error", "unknown_output",
                                     f"{e['source']} ({src['name']}) has no output '{e['source_output']}'; "
                                     f"it has {', '.join(src['outputs']) or 'none'}.", node=e["source"]))
            elif src["output_meta"].get(e["source_output"], {}).get("isConnectable") is False:
                issues.append(_issue("error", "terminal_output",
                                     f"{e['source']} ({src['name']}) ends a branch: its output cannot be wired.",
                                     node=e["source"]))
            if e["target_field"] not in tgt["inputs"]:
                issues.append(_issue("error", "unknown_input",
                                     f"{e['target']} ({tgt['name']}) has no input '{e['target_field']}'; "
                                     f"it has {', '.join(tgt['inputs']) or 'none (a trigger)'}.", node=e["target"]))
        incoming.setdefault(e["target"], []).append(e)

    # Reachability from the triggers (an LLM provider is reached through its agent).
    reached, frontier = set(triggers), list(triggers)
    while frontier:
        here = frontier.pop()
        for e in edges:
            if e["source"] == here and e["target"] not in reached:
                reached.add(e["target"])
                frontier.append(e["target"])
    providers = {e["source"] for e in edges if _is_agent_edge(e, kinds)}
    for nid in specs:
        if nid not in reached and nid not in providers and triggers:
            issues.append(_issue("error", "orphan_node",
                                 f"{nid} is never reached from a trigger: wire it into the chain or remove it.",
                                 node=nid))

    for n in nodes:
        nid, s = n["id"], specs.get(n["id"])
        if not s:
            continue
        params = n.get("params") or {}
        if kinds[nid] == "agent":
            if not any(e["target"] == nid and e["target_field"] == "llm" for e in edges):
                issues.append(_issue("error", "agent_without_llm",
                                     f"Agent {nid} needs an LLM provider node (openai-llm or google-llm) wired "
                                     "into its 'llm' handle.", node=nid))
            if not str(params.get("systemPrompt") or "").strip():
                issues.append(_issue("error", "agent_without_prompt",
                                     f"Agent {nid} has no systemPrompt: write the stage's instruction in it.", node=nid))
        if s["category"] == "agent-llm" and not any(e["source"] == nid for e in edges):
            issues.append(_issue("error", "llm_not_connected",
                                 f"LLM node {nid} feeds no Agent.", node=nid))
        if n["type"] == "function" and not str(params.get("code") or "").strip():
            issues.append(_issue("error", "function_without_code", f"Function {nid} has no code.", node=nid))
        if n["type"] in ("if-else", "filter") and not str(params.get("condition") or "").strip():
            issues.append(_issue("error", "missing_condition",
                                 f"{nid} ({n['type']}) needs a JavaScript 'condition'.", node=nid))
        if n["type"] == "if-else":
            wired = {e["source_output"] for e in edges if e["source"] == nid}
            if len(wired & {"true", "false"}) < 2:
                issues.append(_issue("warning", "branch_unwired",
                                     f"If-Else {nid} has only one branch connected; the other drops its items "
                                     "silently.", node=nid))
        if n["type"] == "switch":
            issues.append(_issue("warning", "switch_rules",
                                 f"Switch {nid}: its rules and output ids are set on the canvas (no published "
                                 "flow shows their format). Define a default output.", node=nid))
        if n["type"] == "loop":
            if not any(e["target"] == nid and e["target_field"] == "next" for e in edges):
                issues.append(_issue("error", "loop_without_next",
                                     f"Loop {nid}: the last node of the loop body must be wired back into "
                                     "its 'next' input.", node=nid))
        if n["type"] == "respond-to-webhook" and not any(specs[t]["name"] == "webhook" for t in triggers):
            issues.append(_issue("error", "respond_without_webhook",
                                 f"{nid} answers a webhook, but the workflow does not start with a webhook.", node=nid))
        for key, value in params.items():
            if has_secret(value, key):
                issues.append(_issue("error", "inline_secret",
                                     f"{nid}.{key} holds a credential: leave it empty for the user to fill in.",
                                     node=nid))
        found: list = []
        _exprs(params, found)
        for ref in found:
            target = specs.get(ref.get("node"))
            if ref.get("node") not in labels:
                issues.append(_issue("error", "expr_unknown_node",
                                     f"{nid} reads the output of '{ref.get('node')}', which is not a node label.",
                                     node=nid))
            elif target and ref.get("outputId") not in target["outputs"] + ["llm"]:
                issues.append(_issue("error", "expr_unknown_output",
                                     f"{nid} reads '{ref.get('node')}'.{ref.get('outputId')}, which has no such "
                                     "output.", node=nid))
        for field in ("code", "condition"):
            text = params.get(field)
            if isinstance(text, str):
                for quoted, bare in _OUTPUTS_REF.findall(text):
                    ref = quoted or bare
                    if ref not in labels:
                        issues.append(_issue("warning", "code_unknown_node",
                                             f"{nid}.{field} reads outputs of '{ref}', which is not a node label.",
                                             node=nid))

    webhooks = [n for n in nodes if n["type"] == "webhook"]
    for w in webhooks:
        deferred = str((w.get("params") or {}).get("respondType") or "").lower() == "deferred"
        if deferred and not any(n["type"] == "respond-to-webhook" for n in nodes):
            issues.append(_issue("error", "deferred_without_respond",
                                 f"Webhook {w['id']} is deferred: the workflow must answer through a "
                                 "respond-to-webhook node.", node=w["id"]))
    return _result(issues)


def _result(issues: list[dict]) -> dict:
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    return {
        "ok": not errors, "errors": errors, "warnings": warnings, "issues": issues,
        "summary": f"{len(errors)} error(s), {len(warnings)} warning(s)",
    }


# --------------------------------------------------------------------------- #
# What the user still fills in
# --------------------------------------------------------------------------- #
def setup_todos(ir: dict) -> list[str]:
    """Credentials and targets a generated workflow leaves empty, plus the nodes
    whose parameters are only set on the canvas."""
    todos = []
    for n in ir.get("nodes") or []:
        s = spec(n["type"])
        if not s:
            continue
        params = n.get("params") or {}
        keys = [k for k in s["params"] if SECRET_KEY.search(k) or TARGET_KEY.match(k)]
        missing = [k for k in keys if not str(params.get(k) if params.get(k) is not None else "").strip()]
        if missing:
            todos.append(f"{n['id']} ({n['type']}): {', '.join(missing)}")
        if not s["params"] and s["category"] not in ("trigger", "display") and n["type"] not in TERMINAL_NODES:
            listed = ", ".join(s["guide_config"]) if s["guide_config"] else "its parameters"
            todos.append(f"{n['id']} ({n['type']}): set {listed} in the Edit Node panel")
        if s["category"] == "trigger" and not s["params"] and s["guide_config"] and n["type"] != "manual-trigger":
            todos.append(f"{n['id']} ({n['type']}): set {', '.join(s['guide_config'])} in the Edit Node panel")
    return todos


# --------------------------------------------------------------------------- #
# Pattern cards
# --------------------------------------------------------------------------- #
FEATURE_WORDS = {
    "schedule": "schedule cron daily weekly every morning hourly periodic interval timer",
    "webhook": "webhook http endpoint form submission api incoming request",
    "event_trigger": "trigger new email row file message event polling",
    "branching": "if else condition branch switch route decide filter",
    "loop": "loop each item batch iterate list",
    "ai_agent": "agent ai llm openai gemini analyse classify summarise generate",
    "database": "database postgres sql mongodb insert select record table",
    "google": "google sheets docs drive forms gmail spreadsheet document",
    "messaging": "slack discord email gmail notify alert message",
    "http": "http api rest call fetch request external",
    "merge": "merge join combine parallel branches",
    "respond": "respond reply webhook response status",
}
_FEATURE_TYPES = {
    "schedule": {"cron", "interval"},
    "webhook": {"webhook"},
    "branching": {"if-else", "switch", "filter"},
    "loop": {"loop"},
    "ai_agent": {"agent"},
    "http": {"http-request"},
    "merge": {"merge"},
    "respond": {"respond-to-webhook"},
}


def _features(types: set[str]) -> list[str]:
    feats = {f for f, ts in _FEATURE_TYPES.items() if types & ts}
    if any(t.endswith("-trigger") for t in types):
        feats.add("event_trigger")
    if any(k in t for t in types for k in ("postgres", "mongo", "sql", "mysql", "supabase")):
        feats.add("database")
    if any(t.startswith("google") or t == "gmail" for t in types):
        feats.add("google")
    if any(k in t for t in types for k in ("slack", "discord", "gmail", "telegram", "teams", "whatsapp")):
        feats.add("messaging")
    return sorted(feats)


def build_card(ir: dict, trusted: bool, harvested_specs: dict) -> dict:
    """The model-facing summary of one automation flow (same shape as
    kb.patterns.build_card, so kb.patterns.search ranks both)."""
    from kb.patterns import EXCERPT_CHARS, plain

    types_by_id = {n["id"]: n["type"] for n in ir["nodes"]}
    order_edges = [e for e in ir["edges"] if e["target_field"] != "next"]
    layers = _layer_nodes(list(types_by_id), order_edges)
    ordered = sorted(ir["nodes"], key=lambda n: (layers.get(n["id"], 0), n["id"]))
    logic = []
    for n in ordered:
        params = n.get("params") or {}
        for field in LOGIC_FIELDS:
            value = params.get(field)
            if isinstance(value, str) and len(value.strip()) > 10:
                cap = EXCERPT_CHARS if field == "systemPrompt" else 220
                text = plain(value)
                logic.append(f"[{plain(n['id'])}] {field}: {text[:cap]}{'…' if len(text) > cap else ''}")
    found = {t: spec(t, harvested_specs) for t in set(types_by_id.values())}
    triggers = sorted(t for t, s in found.items() if s and s["category"] == "trigger")
    return {
        "id": f"automation:{ir['slug']}",
        "platform": "automation",
        "source": "db",
        "name": plain(str(ir["name"]))[:120],
        "description": plain(ir.get("description") or "")[:600],
        "features": _features(set(types_by_id.values())),
        "components": sorted(set(types_by_id.values())),
        "chain": [f"{plain(n['id'])} ({n['type']})" for n in ordered],
        "wiring": [f"{plain(e['source'])}.{e['source_output']} -> {plain(e['target'])}.{e['target_field']}"
                   for e in ir["edges"]],
        "prompts": logic[:10],
        "entry": triggers,
        "exit": sorted(t for t in set(types_by_id.values()) if t in TERMINAL_NODES),
        "buildable": all(s is not None for s in found.values()),
        "trusted": trusted,
        "nodes": len(ir["nodes"]),
    }


def reference_ir(card_id: str | None) -> dict | None:
    """A trusted, lint-clean published workflow the planner chose to adapt (the
    FAI architect's 'check the examples first'), or None. A flow with known
    defects still teaches through its card but is never copied."""
    from kb import store

    if not card_id:
        return None
    slug = card_id.split(":", 1)[-1]
    try:
        ir = store.snapshot().automation_irs.get(slug)
    except store.StoreUnavailable:
        return None
    if not ir or not lint(ir)["ok"]:
        return None
    return ir


def compact_ir(ir: dict, max_chars: int = 30000) -> dict:
    """A reference flow small enough for a prompt: long code and prompts cut."""
    out = copy.deepcopy(ir)
    cap = 1500
    while True:
        for n in out["nodes"]:
            for k, v in list((n.get("params") or {}).items()):
                if isinstance(v, str) and len(v) > cap:
                    n["params"][k] = v[:cap] + " …[cut]"
        if len(json.dumps(out, ensure_ascii=False)) <= max_chars or cap <= 150:
            return out
        cap //= 2
