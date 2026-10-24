"""Deterministic IR -> platform JSON assembler.

The LLM never writes platform JSON directly. It emits a small intermediate
representation (node ids + component types + params + logical edges) and this
module renders the strict payload: exact handle encoding, `xy-edge__` ids,
verbatim component templates and a laid-out canvas.

Handle encoding quirk: the platform serializes handle objects as compact JSON
with every double quote replaced by U+0153 (oe ligature). Edge ids embed those
strings, so they must match byte for byte or the canvas drops the edge.
"""

import copy
import json
import uuid
from collections import defaultdict, deque

from kb.components import TOOLS_METADATA_FIELD, get_template, node_inputs, node_outputs

QUOTE = "œ"  # the platform's stand-in for '"' inside handle strings

COL_WIDTH = 400
ROW_HEIGHT = 220
ORIGIN_Y = 40


def encode_handle(handle: dict) -> str:
    return json.dumps(handle, sort_keys=True, separators=(",", ":"), ensure_ascii=False).replace(
        '"', QUOTE
    )


def decode_handle(encoded: str) -> dict:
    return json.loads(encoded.replace(QUOTE, '"'))


def _source_handle(node_id: str, ctype: str, output_name: str, output_types: list[str]) -> dict:
    return {
        "dataType": ctype,
        "id": node_id,
        "name": output_name,
        "output_types": output_types,
    }


def _target_handle(node_id: str, field_name: str, input_types: list[str], field_type: str) -> dict:
    return {
        "fieldName": field_name,
        "id": node_id,
        "inputTypes": input_types,
        "type": field_type,
    }


def _layer_nodes(node_ids: list[str], edges: list[dict]) -> dict[str, int]:
    """Longest-path layering so the canvas reads left-to-right."""
    incoming = defaultdict(list)
    outgoing = defaultdict(list)
    for e in edges:
        if e["source"] in node_ids and e["target"] in node_ids:
            outgoing[e["source"]].append(e["target"])
            incoming[e["target"]].append(e["source"])

    indegree = {n: len(incoming[n]) for n in node_ids}
    layer = {n: 0 for n in node_ids}
    queue = deque([n for n in node_ids if indegree[n] == 0])
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for nxt in outgoing[node]:
            layer[nxt] = max(layer[nxt], layer[node] + 1)
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    return layer  # cycles keep layer 0; the linter reports them separately


def assemble_flow(ir: dict) -> dict:
    """Render a flow IR into the platform's import format.

    IR shape:
        {
          "name": str, "description": str, "endpoint_name": str | None,
          "nodes": [{"id": str, "type": str, "params": {field: value},
                     "display_name": str | None}],
          "edges": [{"source": str, "source_output": str,
                     "target": str, "target_field": str}]
        }
    """
    ir_nodes = ir.get("nodes", [])
    ir_edges = ir.get("edges", [])
    node_ids = [n["id"] for n in ir_nodes]
    specs = {n["id"]: get_template(n["type"], n.get("variant")) for n in ir_nodes}
    # Per instance: a Smart Router's outputs follow its own routes table, a
    # Prompt Template's inputs follow the {variables} in its text.
    outputs = {n["id"]: node_outputs(specs[n["id"]], n.get("params"), bool(n.get("tool_mode")))
               for n in ir_nodes}
    inputs = {n["id"]: node_inputs(specs[n["id"]], n.get("params")) for n in ir_nodes}
    ctypes = {n["id"]: n["type"] for n in ir_nodes}
    flow_id = ir.get("id") or str(uuid.uuid4())

    layers = _layer_nodes(node_ids, ir_edges)
    per_layer: dict[int, int] = defaultdict(int)

    # A multi-output component records which output the canvas has selected;
    # infer it from the outgoing edges (the shared-LanguageModel pattern).
    used_outputs: dict[str, set[str]] = defaultdict(set)
    for edge in ir_edges:
        used_outputs[edge["source"]].add(edge["source_output"])

    nodes_json = []
    for ir_node in ir_nodes:
        node_id, ctype = ir_node["id"], ir_node["type"]
        spec = specs[node_id]
        node_spec = copy.deepcopy(spec["raw_node"])

        # This field names the flow the node lives in, so re-stamp it.
        if isinstance(node_spec["template"].get("_frontend_node_flow_id"), dict):
            node_spec["template"]["_frontend_node_flow_id"]["value"] = flow_id

        _, extra_fields, variables = inputs[node_id]
        if extra_fields or variables:
            node_spec["template"].update(copy.deepcopy(extra_fields))
            node_spec["custom_fields"] = {"template": variables}

        for field, value in (ir_node.get("params") or {}).items():
            if field in node_spec["template"] and isinstance(node_spec["template"][field], dict):
                node_spec["template"][field]["value"] = value
        node_spec["outputs"] = copy.deepcopy(outputs[node_id][1])
        if ir_node.get("tool_mode"):  # an Agent's tool (kb.components, Tool Mode)
            node_spec["tool_mode"] = True
            node_spec["template"].setdefault("tools_metadata", copy.deepcopy(TOOLS_METADATA_FIELD))
        if ir_node.get("display_name"):
            node_spec["display_name"] = ir_node["display_name"]
        if ir_node.get("last_updated"):
            node_spec["last_updated"] = ir_node["last_updated"]

        layer = layers.get(node_id, 0)
        row = per_layer[layer]
        per_layer[layer] += 1

        data: dict = {
            "id": node_id,
            "node": node_spec,
            "showNode": ir_node.get("show_node", True),
            "type": ctype,
        }
        if len(outputs[node_id][0]) > 1:
            chosen = ir_node.get("selected_output")
            if chosen is None and len(used_outputs[node_id]) == 1:
                chosen = next(iter(used_outputs[node_id]))
            if chosen:
                data["selected_output"] = chosen

        nodes_json.append(
            {
                "data": data,
                "dragging": False,
                "id": node_id,
                "measured": copy.deepcopy(spec.get("measured") or {"width": 320, "height": 130}),
                "position": {"x": layer * COL_WIDTH, "y": ORIGIN_Y + row * ROW_HEIGHT},
                "selected": ir_node.get("selected", False),
                "type": "genericNode",
            }
        )

    edges_json = []
    for edge in ir_edges:
        src, tgt = edge["source"], edge["target"]
        tgt_inputs = inputs[tgt][0]
        src_outputs = outputs[src][0]

        output = next(
            (o for o in src_outputs if o["name"] == edge["source_output"]),
            None,
        )
        if output is None:
            raise ValueError(
                f"{ctypes[src]} has no output '{edge['source_output']}' "
                f"(available: {[o['name'] for o in src_outputs]})"
            )
        target_field = edge["target_field"]
        tgt_input = next(
            (i for i in tgt_inputs if i["field_name"] == target_field),
            None,
        )
        if tgt_input is None:
            raise ValueError(
                f"{ctypes[tgt]} has no input field '{target_field}' "
                f"(available: {[i['field_name'] for i in tgt_inputs]})"
            )

        source_handle = _source_handle(src, ctypes[src], output["name"], output["types"])
        target_handle = _target_handle(
            tgt, target_field, tgt_input["accepts"], tgt_input["handle_type"]
        )
        src_enc, tgt_enc = encode_handle(source_handle), encode_handle(target_handle)

        edges_json.append(
            {
                "animated": False,
                "className": "",
                "data": {"sourceHandle": source_handle, "targetHandle": target_handle},
                "id": f"xy-edge__{src}{src_enc}-{tgt}{tgt_enc}",
                "selected": False,
                "source": src,
                "sourceHandle": src_enc,
                "target": tgt,
                "targetHandle": tgt_enc,
            }
        )

    return {
        "data": {
            "edges": edges_json,
            "nodes": nodes_json,
            "viewport": ir.get("viewport") or {"x": 0, "y": 0, "zoom": 0.8},
        },
        "description": ir.get("description", ""),
        "endpoint_name": ir.get("endpoint_name"),
        "id": flow_id,
        "is_component": False,
        "last_tested_version": ir.get("last_tested_version", "1.7.0"),
        "name": ir.get("name", "Generated Flow"),
        "tags": ir.get("tags", []),
    }
