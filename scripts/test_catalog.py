"""Langflow catalog checks (offline): every native component assembles, a flow of
catalog parts lints, the planner palette finds components by request and by the
Langflow docs, the matcher's port table is scoped, harvested types win.

    .venv/bin/python scripts/test_catalog.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langchain_core.messages import HumanMessage  # noqa: E402

from kb import components, store  # noqa: E402
from kb.assembler import assemble_flow  # noqa: E402
from kb.linter import lint_ir  # noqa: E402

store.use_flows([])  # no published flow: generic blocks + the catalog only

from app.agents import hierarchy  # noqa: E402

failures = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures
    failures += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{'  ' + detail if detail and not ok else ''}")


def E(s, o, t, f):
    return {"source": s, "source_output": o, "target": t, "target_field": f}


def main() -> int:
    catalog = json.loads(store.PLATFORM_PATH.read_text(encoding="utf-8"))
    check("catalog imported (300+ native components)", len(catalog) > 300, str(len(catalog)))
    check("catalog and generic blocks are buildable", set(catalog) | {"LLMStep", "ResultEnvelope"}
          <= set(components.known_types()))

    broken = []
    for ctype in sorted(catalog):
        try:
            assemble_flow({"name": "x", "nodes": [{"id": "n1", "type": ctype, "params": {}}], "edges": []})
        except Exception as exc:
            broken.append(f"{ctype}: {type(exc).__name__}")
    check("every catalog component assembles", not broken, ", ".join(broken[:5]))

    ir = {"name": "Catalog flow", "nodes": [
        {"id": "in", "type": "ChatInput", "params": {}},
        {"id": "prompt", "type": "Prompt Template", "params": {"template": "Answer the customer: {question}"}},
        {"id": "llm", "type": "LanguageModelComponent", "params": {"system_message": "Be brief."}},
        {"id": "out", "type": "ChatOutput", "params": {}}],
        "edges": [E("in", "message", "prompt", "question"), E("prompt", "prompt", "llm", "input_value"),
                  E("llm", "text_output", "out", "input_value")]}
    res = lint_ir(ir)
    check("a flow of catalog parts lints clean", res["ok"] and not res["warnings"], res["summary"])
    check("…and assembles", len(assemble_flow(ir)["data"]["nodes"]) == 4)

    agent_ir = {"name": "Agent with a search tool", "nodes": [
        {"id": "in", "type": "ChatInput", "params": {}},
        {"id": "search", "type": "DuckDuckGoSearchComponent", "tool_mode": True, "params": {}},
        {"id": "model", "type": "OpenAIModel", "params": {}},
        {"id": "agent", "type": "ToolCallingAgent", "params": {"system_prompt": "Answer briefly."}},
        {"id": "out", "type": "ChatOutput", "params": {}}],
        "edges": [E("in", "message", "agent", "input_value"), E("search", "component_as_tool", "agent", "tools"),
                  E("model", "model_output", "agent", "llm"), E("agent", "response", "out", "input_value")]}
    res = lint_ir(agent_ir)
    check("tool mode: a search component as an agent tool lints clean", res["ok"] and not res["warnings"], res["summary"])
    node = next(n for n in assemble_flow(agent_ir)["data"]["nodes"] if n["id"] == "search")["data"]["node"]
    check("tool mode: Toolset output, tool_mode flag and Actions field written",
          node["tool_mode"] is True and [o["name"] for o in node["outputs"]] == ["component_as_tool"]
          and node["template"]["tools_metadata"]["value"] == [])
    plain = dict(agent_ir, nodes=[dict(n, tool_mode=False) for n in agent_ir["nodes"]])
    check("without tool mode the Toolset output does not exist", "unknown_output" in
          [i["code"] for i in lint_ir(plain)["issues"]])
    chat_tool = dict(agent_ir, nodes=[dict(n, tool_mode=n["id"] == "in") for n in agent_ir["nodes"]])
    check("a component without tool inputs cannot be a tool", "tool_mode_unsupported" in
          [i["code"] for i in lint_ir(chat_tool)["issues"]])

    gmail = components.relevant_types("send the reply by email with Gmail", limit=10)
    check("request words find the Gmail component", any("Gmail" in t for t in gmail), str(gmail))
    check("Langflow docs wording names components",
          {"ChatInput", "LoopComponent"} <= set(components.types_mentioned(
              ["Connect the Chat Input component to the Loop component."])))

    q = "answer questions from our PDF policy documents with a vector store"
    pal = hierarchy._palette({"messages": [HumanMessage(content=q)]}, q, hierarchy._langflow_knowledge(q), [])
    check("planner palette: core parts plus vector stores for a RAG request",
          {"ChatInput", "File", "SplitText"} <= set(pal) and any(t in pal for t in ("Chroma", "FAISS", "Pinecone")),
          str(pal[:20]))
    text = components.catalog_lines(pal)
    check("palette lines describe each type", text.count("\n") + 1 == len([t for t in pal if t in catalog or
          t in ("LLMStep", "ResultEnvelope")]))

    plan = {"stages": [{"suggested_type": "ComposioGmailAPIComponent"}]}
    working = hierarchy._working_types({"palette": ["ChatInput"]}, plan, None)
    table = components.port_table(working)
    check("matcher port table is scoped to the plan", "ComposioGmailAPIComponent" in table
          and "Pinecone" not in table and len(table) < 8000, f"{len(table)} chars")

    docs_only = components._documented_only(components._registry())
    check("platform-only components are reported as not buildable",
          "Fusion Knowledge" in str(docs_only) and "Smart Router" not in str(docs_only), str(docs_only))

    # A type harvested from a published flow wins over the catalog's.
    real = {"slug": "x", "title": "x", "trusted": True, "json_schema": {"name": "x", "data": {"nodes": [{
        "id": "ChatInput-1", "data": {"type": "ChatInput", "node": {
            **catalog["ChatInput"]["variants"][catalog["ChatInput"]["default_variant"]]["raw_node"],
            "display_name": "Harvested Chat Input"}}}], "edges": []}}}
    snap = store.build([real])
    check("harvested type takes precedence over the catalog",
          snap.registry["ChatInput"]["variants"][snap.registry["ChatInput"]["default_variant"]]["display_name"]
          == "Harvested Chat Input")

    print("\ncatalog OK" if not failures else f"\n{failures} check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
