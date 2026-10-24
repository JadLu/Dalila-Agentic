"""Tier 4: deterministic flow validation.

Runs on the IR before assembly, so a broken flow is caught and repaired without
ever reaching the canvas. No LLM involved — every rule is mechanical.
"""

from collections import defaultdict

from kb.components import can_be_tool, get_template, is_router, known_types, node_inputs, node_outputs, resolve

# Nodes that legitimately terminate a pipeline (no outgoing edge required).
TERMINAL_HINTS = ("ChatOutput", "OrchestratorCallback", "TextOutput", "APIRequest")
# Nodes that legitimately start a pipeline (no incoming edge required).
# A shared LanguageModel is configured in place and feeds consumers, so it
# never needs an inbound edge.
SOURCE_HINTS = ("ChatInput", "Webhook", "LanguageModel", "TextInput")
# Output types that configure a consumer rather than carry request data.
PROVIDER_TYPES = {"LanguageModel", "Embeddings", "Tool"}

Severity = str  # "error" | "warning"


def _issue(severity: Severity, code: str, message: str, **where) -> dict:
    return {"severity": severity, "code": code, "message": message, **where}


def lint_ir(ir: dict) -> dict:
    """Validate a flow IR. Returns {ok, errors, warnings, issues}."""
    issues: list[dict] = []
    nodes = ir.get("nodes") or []
    edges = ir.get("edges") or []

    if not nodes:
        issues.append(_issue("error", "empty_flow", "Flow has no nodes."))
        return _result(issues)

    # --- node identity and resolvability -------------------------------------
    seen: dict[str, int] = defaultdict(int)
    specs: dict[str, dict] = {}
    outputs: dict[str, list[dict]] = {}
    inputs: dict[str, list[dict]] = {}
    for node in nodes:
        nid, ctype = node.get("id"), node.get("type")
        if not nid:
            issues.append(_issue("error", "missing_node_id", f"Node without id: {node}"))
            continue
        seen[nid] += 1
        if seen[nid] > 1:
            issues.append(
                _issue("error", "duplicate_node_id", f"Node id '{nid}' used more than once.", node=nid)
            )
        entry = resolve(ctype) if ctype else None
        if entry is None:
            issues.append(
                _issue(
                    "error",
                    "unknown_component",
                    f"Unknown component type '{ctype}'. Known types: {', '.join(known_types())}",
                    node=nid,
                )
            )
            continue
        try:
            specs[nid] = get_template(entry["type"], node.get("variant"))
        except KeyError as exc:
            issues.append(_issue("error", "unknown_variant", str(exc), node=nid))
            continue
        if node.get("tool_mode") and not can_be_tool(specs[nid]):
            issues.append(_issue(
                "error", "tool_mode_unsupported",
                f"'{nid}' ({ctype}) cannot run in tool mode: none of its inputs is a tool input.", node=nid))
        outputs[nid] = node_outputs(specs[nid], node.get("params"), bool(node.get("tool_mode")))[0]
        inputs[nid] = node_inputs(specs[nid], node.get("params"))[0]

    # --- edge endpoints, ports and type compatibility ------------------------
    fan_in: dict[tuple[str, str], int] = defaultdict(int)
    has_out: set[str] = set()
    has_in: set[str] = set()

    for edge in edges:
        src, tgt = edge.get("source"), edge.get("target")
        out_name, field = edge.get("source_output"), edge.get("target_field")

        if src not in specs:
            issues.append(
                _issue("error", "dangling_edge", f"Edge source '{src}' is not a node in this flow.")
            )
        if tgt not in specs:
            issues.append(
                _issue("error", "dangling_edge", f"Edge target '{tgt}' is not a node in this flow.")
            )
        if src not in specs or tgt not in specs:
            continue

        has_out.add(src)
        has_in.add(tgt)
        fan_in[(tgt, field)] += 1

        output = next((o for o in outputs[src] if o["name"] == out_name), None)
        if output is None:
            issues.append(
                _issue(
                    "error",
                    "unknown_output",
                    f"'{src}' has no output '{out_name}'. "
                    f"Available: {[o['name'] for o in outputs[src]]}",
                    node=src,
                )
            )
        port = next((i for i in inputs[tgt] if i["field_name"] == field), None)
        if port is None:
            issues.append(
                _issue(
                    "error",
                    "unknown_input",
                    f"'{tgt}' has no input field '{field}'. "
                    f"Available: {[i['field_name'] for i in inputs[tgt]]}",
                    node=tgt,
                )
            )

        if output and port and not (set(output["types"]) & set(port["accepts"])):
            issues.append(
                _issue(
                    "error",
                    "type_mismatch",
                    f"'{src}.{out_name}' emits {output['types']} but "
                    f"'{tgt}.{field}' accepts {port['accepts']}.",
                    node=tgt,
                )
            )

    for (tgt, field), count in fan_in.items():
        if count > 1 and tgt in specs:
            port = next((i for i in inputs[tgt] if i["field_name"] == field), None)
            if port and not port["is_list"]:
                issues.append(
                    _issue(
                        "error",
                        "fan_in_conflict",
                        f"'{tgt}.{field}' receives {count} edges but is not a list input.",
                        node=tgt,
                    )
                )

    # --- routing ----------------------------------------------------------------
    # Branching is allowed: the platform runs Smart Routers and parallel fan-out
    # (both appear in real exports). A router only routes when at least two of
    # its route outputs lead somewhere; with one, it is an expensive pass-through.
    types_by_id = {n["id"]: (n.get("type") or "") for n in nodes if n.get("id")}
    for nid, spec in specs.items():
        if not is_router(spec):
            continue
        used = {
            e.get("source_output") for e in edges
            if e.get("source") == nid and e.get("target") in specs
        }
        routes = [o["name"] for o in outputs[nid]]
        if len(used & set(routes)) < 2:
            issues.append(
                _issue(
                    "error",
                    "router_without_routes",
                    f"Router '{nid}' has {len(used & set(routes))} connected route output(s) "
                    f"of {routes}. Give it one route per case in its 'routes' param and "
                    "connect each route output to the node that handles that case.",
                    node=nid,
                )
            )

    # --- a model node is either shared config or a step, never both ----------
    # Wiring text into a model's input_value and taking its text_output is a
    # normal processing step (the jour16 exports do it). Feeding other nodes its
    # model_output at the same time makes one node both the shared model config
    # and a step in the pipeline, which is how request data used to get lost.
    gives_model = {
        e.get("source") for e in edges
        if e.get("source") in specs and e.get("target") in specs
        and "LanguageModel" in {
            t for o in outputs[e["source"]] if o["name"] == e.get("source_output")
            for t in o["types"]
        }
    }
    for edge in edges:
        tgt = edge.get("target")
        if tgt in specs and tgt in gives_model:
            issues.append(
                _issue(
                    "error",
                    "llm_input_wired",
                    f"'{tgt}.{edge.get('target_field')}' receives an edge, but '{tgt}' also "
                    "supplies its model to other nodes. Use it either as shared model "
                    "config (nothing wired in) or as a processing step (text in, "
                    "text_output out); add a second model node for the other role.",
                    node=tgt,
                )
            )

    # --- metadata fields are not payload carriers -----------------------------
    for edge in edges:
        if edge.get("target") in specs and edge.get("target_field") == "model_label":
            issues.append(
                _issue(
                    "warning",
                    "meta_field_as_payload",
                    f"'{edge['target']}.model_label' is free text copied into "
                    "meta.model, not the response body. Anything wired into it is "
                    "dropped from the answer the user receives.",
                    node=edge["target"],
                )
            )

    # --- connectivity ---------------------------------------------------------
    # Nodes that only hand configuration to others (a model, embeddings, an
    # agent tool) or read everything from their own params (a File) are set up
    # in place and need no incoming edge.
    out_types: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        src = edge.get("source")
        if src in specs and edge.get("target") in specs:
            output = next((o for o in outputs[src] if o["name"] == edge.get("source_output")), None)
            out_types[src] |= set(output["types"]) if output else {""}

    def configured_in_place(nid: str) -> bool:
        if out_types[nid] and out_types[nid] <= PROVIDER_TYPES:
            return True
        template = specs[nid]["raw_node"].get("template", {})
        return all((template.get(p["field_name"]) or {}).get("advanced") for p in inputs[nid])

    for node in nodes:
        nid, ctype = node.get("id"), node.get("type") or ""
        if nid not in specs:
            continue
        isolated = nid not in has_in and nid not in has_out
        if isolated and len(nodes) > 1:
            issues.append(
                _issue("error", "orphan_node", f"'{nid}' has no connections.", node=nid)
            )
            continue
        if (nid not in has_in and not any(h in ctype for h in SOURCE_HINTS)
                and not configured_in_place(nid)):
            issues.append(
                _issue(
                    "warning",
                    "no_input",
                    f"'{nid}' has no incoming edge; it will run with unset inputs.",
                    node=nid,
                )
            )
        if nid not in has_out and not any(h in ctype for h in TERMINAL_HINTS):
            issues.append(
                _issue(
                    "warning",
                    "dead_end",
                    f"'{nid}' produces output that nothing consumes.",
                    node=nid,
                )
            )

    # --- required inputs left unsatisfied ------------------------------------
    connected_fields: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if edge.get("target") in specs:
            connected_fields[edge["target"]].add(edge.get("target_field"))
    params_by_node = {n["id"]: (n.get("params") or {}) for n in nodes if n.get("id")}
    tool_nodes = {n["id"] for n in nodes if n.get("tool_mode")}
    for nid, spec in specs.items():
        template = spec["raw_node"].get("template", {})
        for port in inputs[nid]:
            if not port["required"]:
                continue
            # In tool mode the agent fills a tool input when it calls the tool.
            if nid in tool_nodes and (template.get(port["field_name"]) or {}).get("tool_mode"):
                continue
            if port["field_name"] in connected_fields[nid]:
                continue
            if params_by_node.get(nid, {}).get(port["field_name"]):
                continue
            issues.append(
                _issue(
                    "error",
                    "missing_required_input",
                    f"'{nid}.{port['field_name']}' is required but neither connected nor set.",
                    node=nid,
                )
            )

    # --- cycles ---------------------------------------------------------------
    for cycle in _find_cycles(list(specs), edges):
        issues.append(
            _issue(
                "error",
                "cycle",
                f"Cycle detected: {' -> '.join(cycle)}. The canvas executes a DAG.",
            )
        )

    if not any(any(h in (n.get("type") or "") for h in TERMINAL_HINTS) for n in nodes):
        issues.append(
            _issue(
                "warning",
                "no_terminal",
                "Flow has no ChatOutput or OrchestratorCallback, so results go nowhere.",
            )
        )

    return _result(issues)


def _find_cycles(node_ids: list[str], edges: list[dict]) -> list[list[str]]:
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge.get("source") in node_ids and edge.get("target") in node_ids:
            adjacency[edge["source"]].append(edge["target"])

    cycles: list[list[str]] = []
    state: dict[str, int] = {}  # 0 unvisited, 1 on stack, 2 done

    def visit(node: str, stack: list[str]) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in adjacency[node]:
            if state.get(nxt, 0) == 0:
                visit(nxt, stack)
            elif state.get(nxt) == 1:
                cycles.append(stack[stack.index(nxt):] + [nxt])
        stack.pop()
        state[node] = 2

    for nid in node_ids:
        if state.get(nid, 0) == 0:
            visit(nid, [])
    return cycles


def _result(issues: list[dict]) -> dict:
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
        "summary": f"{len(errors)} error(s), {len(warnings)} warning(s)",
    }
