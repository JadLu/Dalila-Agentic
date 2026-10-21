"""Tier 4: deterministic flow validation.

Runs on the IR before assembly, so a broken flow is caught and repaired without
ever reaching the canvas. No LLM involved — every rule is mechanical.
"""

from collections import defaultdict

from kb.components import get_template, known_types, resolve

# Nodes that legitimately terminate a pipeline (no outgoing edge required).
TERMINAL_HINTS = ("ChatOutput", "OrchestratorCallback")
# Nodes that legitimately start a pipeline (no incoming edge required).
# A shared LanguageModel is configured in place and feeds consumers, so it
# never needs an inbound edge.
SOURCE_HINTS = ("ChatInput", "Webhook", "LanguageModel")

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

        output = next((o for o in specs[src]["outputs"] if o["name"] == out_name), None)
        if output is None:
            issues.append(
                _issue(
                    "error",
                    "unknown_output",
                    f"'{src}' has no output '{out_name}'. "
                    f"Available: {[o['name'] for o in specs[src]['outputs']]}",
                    node=src,
                )
            )
        port = next((i for i in specs[tgt]["inputs"] if i["field_name"] == field), None)
        if port is None:
            issues.append(
                _issue(
                    "error",
                    "unknown_input",
                    f"'{tgt}' has no input field '{field}'. "
                    f"Available: {[i['field_name'] for i in specs[tgt]['inputs']]}",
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
            port = next((i for i in specs[tgt]["inputs"] if i["field_name"] == field), None)
            if port and not port["is_list"]:
                issues.append(
                    _issue(
                        "error",
                        "fan_in_conflict",
                        f"'{tgt}.{field}' receives {count} edges but is not a list input.",
                        node=tgt,
                    )
                )

    # --- branching ------------------------------------------------------------
    # A shared LanguageModelComponent legitimately fans out to every processor's
    # 'llm' input. Nothing else may: with no router or merge component, a second
    # outgoing path can never be rejoined, so the matcher always ends up faking
    # the join by abusing some unrelated field downstream.
    types_by_id = {n["id"]: (n.get("type") or "") for n in nodes if n.get("id")}
    targets: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if edge.get("source") in specs and edge.get("target") in specs:
            targets[edge["source"]].add(edge["target"])
    for src, outs in sorted(targets.items()):
        if len(outs) > 1 and "LanguageModel" not in types_by_id.get(src, ""):
            issues.append(
                _issue(
                    "error",
                    "branch_not_supported",
                    f"'{src}' feeds {len(outs)} nodes ({', '.join(sorted(outs))}). "
                    "The canvas has no branch, router or merge component, so a flow "
                    "must stay one linear chain. Keep a single downstream node and "
                    "put the alternatives in its prompt.",
                    node=src,
                )
            )

    # --- the shared model node is configured, never wired into ----------------
    for edge in edges:
        tgt = edge.get("target")
        if tgt in specs and "LanguageModel" in types_by_id.get(tgt, ""):
            issues.append(
                _issue(
                    "error",
                    "llm_input_wired",
                    f"'{tgt}.{edge.get('target_field')}' receives an edge. A "
                    "LanguageModelComponent only configures a model; request data "
                    "must pass through a processor node's 'packet' + 'llm' pair.",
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
        if nid not in has_in and not any(h in ctype for h in SOURCE_HINTS):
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
    for nid, spec in specs.items():
        for port in spec["inputs"]:
            if not port["required"]:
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
