"""Automation workflows (F-Automation), offline.

Covers: telling automation exports from agentic ones (whatever flow_type says),
credentials never surviving harvest, the FAI guide mapping onto the palette,
assembly into the canvas' export format, every linter rule, pattern cards kept
per platform, and the graph's platform guards.

    .venv/bin/python scripts/test_automation.py

Set AUTOMATION_EXAMPLES_DIR to a folder of real automation exports to also
harvest them, rebuild every lint-clean one and check no credential survives.
"""

import copy
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kb import automation, fai_guide, store  # noqa: E402
from kb.patterns import search  # noqa: E402

FAILURES = []

FAKE_SECRETS = ["sk-proj-FAKEFAKEFAKE", "GOCSPX-FAKE", "xoxb-FAKE-TOKEN", "1//0FAKEREFRESH", "pg-FAKE-pass"]


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def node(nid, name, label, category, params=None, inputs=("input",), outputs=("success", "error")):
    return {
        "id": nid, "position": {"x": 0, "y": 0}, "type": category, "width": 64, "height": 64,
        "data": {"name": name, "label": label, "inputs": {p: {"label": p} for p in inputs},
                 "outputs": {p: {"label": p} for p in outputs}, "description": "",
                 "showRunningStatus": True, "parameters": params or {}, "_morphing": False},
        "selected": False,
    }


def conn(src, sh, tgt, th, kind="directed"):
    return {"source": src, "sourceHandle": sh, "target": tgt, "targetHandle": th, "type": kind,
            "id": f"{src}-{tgt}", "data": {"isAnimated": False}}


EXPORT = [{
    "name": "Daily stock alert", "variables": {}, "secrets": {},
    "nodes": [
        node("n1", "cron", "Every Morning", "trigger", {"schedule": "0 8 * * *", "timezone": "Africa/Casablanca"},
             inputs=()),
        node("n2", "function", "Build Query", "action",
             {"code": "return `SELECT sku, qty FROM stock WHERE qty < 5;`;"}),
        node("n3", "postgres-action", "Low Stock", "action",
             {"operation": "Execute SQL query", "host": "db.example.internal", "user": "admin",
              "password": FAKE_SECRETS[4], "database": "shop", "ssl": True,
              "executeQueryParams": {"query": {"$expr": "output", "node": "Build Query", "outputId": "success"},
                                     "acknowledgeRisk": True}}),
        node("n4", "if-else", "Any Low?", "utility", {"condition": "input?.rows?.length > 0"},
             outputs=("true", "false")),
        node("n5", "openai-llm", "OpenAI LLM", "agent-llm", {"apiKey": FAKE_SECRETS[0], "temperature": 0}),
        node("n6", "agent", "Write Alert", "agent",
             {"systemPrompt": "Write a short restock alert listing every SKU and quantity: {{input}}",
              "threadId": "1"}),
        node("n7", "slack-action", "Post Alert", "action",
             {"operation": "message", "token": FAKE_SECRETS[2], "channel": "#ops",
              "text": {"$expr": "output", "node": "Write Alert", "outputId": "success", "path": "text"},
              "auth": {"type": "bearer", "value": "hidden-in-auth"}}),
        node("n8", "log", "Nothing To Do", "display", outputs=("success",)),
        node("n9", "google-sheets-values", "Archive", "action",
             {"operation": "append", "clientSecret": FAKE_SECRETS[1], "refreshToken": FAKE_SECRETS[3],
              "spreadsheetId": "1AbCdEf", "range": "Sheet1!A:C"}),
    ],
    "connections": [
        conn("n1", "success", "n2", "input"), conn("n2", "success", "n3", "input"),
        conn("n3", "success", "n4", "input"), conn("n4", "true", "n6", "input"),
        conn("n5", "llm", "n6", "llm", "agentConnection"), conn("n6", "success", "n7", "input"),
        conn("n4", "false", "n8", "input"), conn("n7", "success", "n9", "input"),
        conn("n7", "success", "ghost-node", "input"),  # the canvas keeps edges to deleted nodes
    ],
    "status": "stopped", "userId": "someone", "tenantId": "tenant",
}]

AGENTIC = {"name": "Tiny agentic", "data": {"nodes": [], "edges": []}}

ROWS = [
    {"slug": "stock-alert", "title": "Daily stock alert", "json_schema": EXPORT, "trusted": True,
     "flow_type": "Agentic"},  # mislabelled on purpose
    {"slug": "stock-alert-copy", "title": "Copy by someone else", "json_schema": copy.deepcopy(EXPORT),
     "trusted": False, "flow_type": "Automation"},
    {"slug": "tiny-agentic", "title": "Tiny agentic", "json_schema": AGENTIC, "trusted": True,
     "flow_type": "Agentic"},
]


def test_detection_and_store():
    check("automation export recognised", automation.is_automation_export(EXPORT))
    check("graph object recognised too", automation.is_automation_export(EXPORT[0]))
    check("agentic export not taken for automation", not automation.is_automation_export(AGENTIC))
    store.use_flows(ROWS)
    snap = store.snapshot()
    by_slug = {f["slug"]: f for f in snap.flows}
    check("platform read from the JSON", by_slug["stock-alert"]["platform"] == "automation"
          and by_slug["tiny-agentic"]["platform"] == "agentic", json.dumps(by_slug))
    check("flow_type mismatch reported", "note" in by_slug["stock-alert"] and "note" not in by_slug["stock-alert-copy"])
    check("trusted flow supplies node shapes", by_slug["stock-alert"]["used_for"] == "card+nodes")
    check("untrusted flow gives a card only", by_slug["stock-alert-copy"]["used_for"] == "card")
    check("only trusted IRs kept", set(snap.automation_irs) == {"stock-alert"}, str(list(snap.automation_irs)))
    ir = snap.automation_irs["stock-alert"]
    check("dangling connection dropped", all(e["target"] != "ghost-node" for e in ir["edges"]) and len(ir["edges"]) == 8)
    summary = store.summary()
    check("summary counts platforms", summary["automation_flows"] == 2 and summary["agentic_flows"] == 1, str(summary))


def test_no_secret_survives():
    snap = store.snapshot()
    blob = json.dumps([snap.automation_specs, snap.automation_irs, snap.cards], ensure_ascii=False)
    leaked = [s for s in FAKE_SECRETS + ["hidden-in-auth"] if s in blob]
    check("credentials blanked everywhere in the snapshot", not leaked, f"leaked: {leaked}")
    pg = snap.automation_specs["postgres-action"]["params"]
    check("author's targets are not offered as defaults", pg.get("host") is None and pg.get("database") is None, str(pg))
    check("settings kept as examples", pg.get("ssl") is True and pg.get("operation") == "Execute SQL query")
    frozen = automation.NODES_PATH.read_text(encoding="utf-8") if automation.NODES_PATH.exists() else "{}"
    check("frozen node shapes carry no credential", not automation.has_secret(json.loads(frozen)))


def test_guide_and_palette():
    nodes = fai_guide.nodes()
    check("35 documented nodes", len(nodes) == 35, str(len(nodes)))
    missing = [n for n in nodes if n not in automation.palette()]
    check("every documented node exists on the canvas", not missing, str(missing))
    for name in ("webhook", "if-else", "agent"):
        check(f"guide has config and pitfalls for {name}", nodes[name]["config"] and nodes[name]["watch_out"])
    check("unknown node name rejected", automation.spec("definitely-not-a-node") is None)
    check("palette node accepted as undocumented", (automation.spec("telegram-webhook") or {}).get("source") == "palette")
    check("palette trigger categorised", (automation.spec("telegram-webhook") or {}).get("category") == "trigger")
    hits = [e["node"] for e in fai_guide.search("mqtt sensor temperature alert", limit=3)]
    check("guide search finds the MQTT trigger", "mqtt-trigger" in hits, str(hits))


def test_assemble():
    ir = store.snapshot().automation_irs["stock-alert"]
    lint = automation.lint(ir)
    check("harvested example lints clean", lint["ok"], json.dumps(lint["errors"]))
    graph = automation.assemble(ir)
    check("assembled graph re-reads as an automation export", automation.is_automation_export([graph]))
    check("export keys", set(graph) == {"name", "variables", "secrets", "nodes", "connections"})
    ids = [n["id"] for n in graph["nodes"]]
    check("ids are 24-char, unique and stable", len(set(ids)) == len(ids) and all(len(i) == 24 for i in ids)
          and ids == [n["id"] for n in automation.assemble(ir)["nodes"]])
    kinds = {(c["sourceHandle"], c["targetHandle"]): c["type"] for c in graph["connections"]}
    check("llm -> agent is an agentConnection", kinds.get(("llm", "llm")) == "agentConnection")
    check("other connections are directed", kinds.get(("true", "input")) == "directed")
    labels = {n["data"]["label"]: n for n in graph["nodes"]}
    check("labels kept (expressions refer to them)",
          labels["Low Stock"]["data"]["parameters"]["executeQueryParams"]["query"]["node"] == "Build Query")
    check("log is a non-connectable display node", labels["Nothing To Do"]["type"] == "display"
          and labels["Nothing To Do"]["data"]["outputs"]["success"].get("isConnectable") is False)
    x = {n["data"]["label"]: n["position"]["x"] for n in graph["nodes"]}
    check("laid out left to right", x["Every Morning"] < x["Build Query"] < x["Low Stock"] < x["Write Alert"])
    todos = automation.setup_todos(ir)
    check("credentials listed as still to configure",
          any("Post Alert" in t and "token" in t for t in todos) and any("Low Stock" in t and "password" in t for t in todos),
          str(todos))
    from app.agents.hierarchy import _diagram

    paths = _diagram(ir)
    check("diagram shows both branches", any("─(true)→ Write Alert" in p for p in paths)
          and any("─(false)→ Nothing To Do" in p for p in paths), str(paths))


def _with(ir, mutate):
    out = copy.deepcopy(ir)
    mutate(out)
    return out


def _node(ir, label):
    return next(n for n in ir["nodes"] if n["id"] == label)


def test_linter_rules():
    base = store.snapshot().automation_irs["stock-alert"]
    cases = {
        "empty_flow": {"nodes": [], "edges": []},
        "no_trigger": _with(base, lambda ir: _node(ir, "Every Morning").update(type="function", params={"code": "x"})),
        "unknown_node_type": _with(base, lambda ir: _node(ir, "Archive").update(type="made-up-node")),
        "duplicate_label": _with(base, lambda ir: ir["nodes"].append(dict(_node(ir, "Archive")))),
        "unknown_output": _with(base, lambda ir: ir["edges"][0].update(source_output="done")),
        "unknown_input": _with(base, lambda ir: ir["edges"][0].update(target_field="input2")),
        "orphan_node": _with(base, lambda ir: ir["nodes"].append(
            {"id": "Stray", "type": "function", "params": {"code": "return 1;"}})),
        "agent_without_llm": _with(base, lambda ir: ir["edges"].remove(
            next(e for e in ir["edges"] if e["target_field"] == "llm"))),
        "agent_without_prompt": _with(base, lambda ir: _node(ir, "Write Alert")["params"].pop("systemPrompt")),
        "llm_as_step": _with(base, lambda ir: ir["edges"].append(
            {"source": "OpenAI LLM", "source_output": "success", "target": "Archive", "target_field": "input"})),
        "function_without_code": _with(base, lambda ir: _node(ir, "Build Query")["params"].pop("code")),
        "missing_condition": _with(base, lambda ir: _node(ir, "Any Low?")["params"].pop("condition")),
        "terminal_output": _with(base, lambda ir: ir["edges"].append(
            {"source": "Nothing To Do", "source_output": "success", "target": "Archive", "target_field": "input"})),
        "respond_without_webhook": _with(base, lambda ir: ir["nodes"].append(
            {"id": "Reply", "type": "respond-to-webhook", "params": {"status": 200}}) or ir["edges"].append(
            {"source": "Archive", "source_output": "success", "target": "Reply", "target_field": "input"})),
        "inline_secret": _with(base, lambda ir: _node(ir, "Post Alert")["params"].update(token="xoxb-123")),
        "expr_unknown_node": _with(base, lambda ir: _node(ir, "Low Stock")["params"]["executeQueryParams"]["query"]
                                   .update(node="Nope")),
        "loop_without_next": _with(base, lambda ir: ir["nodes"].append(
            {"id": "Each", "type": "loop", "params": {}}) or ir["edges"].append(
            {"source": "Archive", "source_output": "success", "target": "Each", "target_field": "input"})),
        "deferred_without_respond": _with(base, lambda ir: _node(ir, "Every Morning").update(
            type="webhook", params={"method": "post", "path": "/hook/x", "respondType": "deferred"})),
    }
    for code, ir in cases.items():
        found = {i["code"] for i in automation.lint(ir)["errors"]}
        check(f"lint: {code}", code in found, str(sorted(found)))
    warn = {
        "branch_unwired": _with(base, lambda ir: ir["edges"].remove(
            next(e for e in ir["edges"] if e["source_output"] == "false"))),
        "code_unknown_node": _with(base, lambda ir: _node(ir, "Build Query")["params"].update(
            code="return outputs?.['Missing Node']?.success;")),
        "switch_rules": _with(base, lambda ir: _node(ir, "Any Low?").update(type="switch")),
        "undocumented_node": _with(base, lambda ir: _node(ir, "Archive").update(type="telegram-bot")),
    }
    for code, ir in warn.items():
        found = {i["code"] for i in automation.lint(ir)["issues"]}
        check(f"lint warning: {code}", code in found, str(sorted(found)))


def test_patterns_per_platform():
    hits = search("daily stock alert slack postgres restock", platform="automation")
    check("automation request finds the automation card", bool(hits) and hits[0]["platform"] == "automation",
          str([h["id"] for h in hits]))
    check("agentic search never returns automation cards",
          all(c.get("platform", "agentic") == "agentic"
              for c in search("daily stock alert slack postgres restock", platform="agentic")))
    check("reference IR offered only when trusted and lint-clean",
          automation.reference_ir("automation:stock-alert") is not None
          and automation.reference_ir("automation:stock-alert-copy") is None)


def test_graph_guards():
    from app.agents.hierarchy import _current_ir, _missing_business_logic

    auto_ir = store.snapshot().automation_irs["stock-alert"]
    check("an automation IR is not edited by an agentic turn",
          _current_ir({"ir": auto_ir, "platform": "agentic"}) is None
          and _current_ir({"ir": auto_ir, "platform": "automation"}) is auto_ir)
    plan = {"stages": [{"instruction": "alert when stock is low"}]}
    blank = _with(auto_ir, lambda ir: [n["params"].pop(k, None) for n in ir["nodes"] for k in ("code", "condition", "systemPrompt")])
    check("business-logic gate reads automation fields",
          _missing_business_logic({"plan": plan, "ir": auto_ir}) is None
          and _missing_business_logic({"plan": plan, "ir": blank}) is not None)


def test_real_examples():
    folder = os.getenv("AUTOMATION_EXAMPLES_DIR")
    if not folder:
        print("[SKIP] real examples (set AUTOMATION_EXAMPLES_DIR)")
        return
    rows = []
    raw_secrets = []
    for i, path in enumerate(sorted(Path(folder).glob("*.json"))):
        export = json.loads(path.read_text(encoding="utf-8"))
        if not automation.is_automation_export(export):
            continue
        rows.append({"slug": f"real-{i}", "title": path.stem, "json_schema": export, "trusted": True})
        for n in automation.graph_of(export)["nodes"]:
            for k, v in (n["data"].get("parameters") or {}).items():
                if isinstance(v, str) and len(v) > 12 and automation.SECRET_KEY.search(k):
                    raw_secrets.append(v)
    store.use_flows(rows)
    snap = store.snapshot()
    blob = json.dumps([snap.automation_specs, snap.automation_irs, snap.cards], ensure_ascii=False)
    check(f"real exports: none of {len(raw_secrets)} credentials survives", not any(s in blob for s in raw_secrets))
    for slug, ir in snap.automation_irs.items():
        if not automation.lint(ir)["ok"]:
            print(f"[INFO] {ir['name']}: has lint errors, card only")
            continue
        rebuilt = automation.flow_ir([automation.assemble(ir)], slug)
        same = ([(n["id"], n["type"], n["params"]) for n in rebuilt["nodes"]]
                == [(n["id"], n["type"], n["params"]) for n in ir["nodes"]]
                and sorted(map(json.dumps, rebuilt["edges"])) == sorted(map(json.dumps, ir["edges"])))
        check(f"real export rebuilds: {ir['name'][:50]}", same)


def main() -> int:
    test_detection_and_store()
    test_no_secret_survives()
    test_guide_and_palette()
    test_assemble()
    test_linter_rules()
    test_patterns_per_platform()
    test_graph_guards()
    test_real_examples()
    store.use_flows(None)
    print(f"\n{len(FAILURES)} failure(s)" + (f": {', '.join(FAILURES)}" if FAILURES else ""))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
