"""LangChain tool wrappers over the knowledge base.

Bound to the conversational and specialist agents. Assembly and linting are
deliberately not tools: they are deterministic graph nodes so the pipeline
cannot skip validation.
"""

import json

from langchain_core.tools import tool

from kb import archetypes, automation, components, doc_search, fai_guide, langflow_docs


@tool
def lookup_component(type_name: str) -> str:
    """Get the exact schema of a platform component: input ports with the data
    types they accept, output ports with the types they emit, and configurable
    parameters. Use before wiring a node. Accepts a type name like
    'RequestParser' or a display name like 'Chat Input'."""
    spec = components.lookup_component(type_name)
    if spec is None:
        return (
            f"No component '{type_name}'. Buildable types: "
            f"{', '.join(components.known_types())}"
        )
    return json.dumps(spec, indent=1, ensure_ascii=False)


@tool
def find_components(query: str) -> str:
    """Search platform components by keyword when the exact type name is
    unknown (e.g. 'webhook', 'validator', 'language model')."""
    hits = components.search_components(query)
    if not hits:
        return f"Nothing matched '{query}'. Buildable types: {', '.join(components.known_types())}"
    return json.dumps(
        [{"type": h["type"], "display_name": h["display_name"], "outputs": h["outputs"]} for h in hits],
        indent=1,
        ensure_ascii=False,
    )


@tool
def component_catalog() -> str:
    """List every component: the buildable ones with a harvested schema, and the
    documented-only family names that need a real flow export before use."""
    return json.dumps(components.catalog_overview(), indent=1, ensure_ascii=False)


@tool
def components_by_port(data_type: str, direction: str = "produces") -> str:
    """Find components by port type to resolve a wiring gap. `data_type` is a
    platform type such as Message, Data or LanguageModel. `direction` is
    'produces' (emits it) or 'accepts' (consumes it)."""
    if direction == "accepts":
        return json.dumps(components.components_accepting(data_type))
    return json.dumps(components.components_producing(data_type))


@tool
def list_flow_templates() -> str:
    """List the reference agents (flow archetypes) harvested from the platform's reference
    agents. They show what those three agents do and the platform's JSON format; new
    flows are designed from scratch, not adapted from them."""
    return json.dumps(archetypes.list_archetypes(), indent=1, ensure_ascii=False)


@tool
def get_flow_template(slug: str) -> str:
    """Get a reference agent's nodes and edges, to explain how it works.
    Accepts a slug or partial name such as 'Translator' or 'Agent 2'."""
    arch = archetypes.get_archetype(slug)
    if arch is None:
        known = [a["slug"] for a in archetypes.list_archetypes()]
        return f"No template '{slug}'. Available: {known}"
    return json.dumps(arch, indent=1, ensure_ascii=False)


@tool
def explain_flow_template(slug: str) -> str:
    """Describe an archetype stage by stage, including how data flows between
    its nodes. Use to explain how an existing reference agent works."""
    described = archetypes.describe_pipeline(slug)
    if described is None:
        return f"No template '{slug}'."
    return json.dumps(described, indent=1, ensure_ascii=False)


@tool
def search_platform_docs(query: str) -> str:
    """Search the platform guide for high-level concepts: component families,
    external bundles, projects/flows/canvas, and design best practice. Use for
    'what can the platform do' questions, not for node wiring details."""
    hits = doc_search.search_docs(query)
    if not hits:
        return f"Nothing in the guide matched '{query}'. Outline: {doc_search.guide_outline()}"
    return json.dumps(hits, indent=1, ensure_ascii=False)


@tool
def search_langflow_docs(query: str) -> str:
    """Search the official Langflow documentation (docs.langflow.org, stored as a
    local snapshot). Use it to learn what a Langflow component or concept is for,
    its inputs and outputs, and how it is usually wired. Write the query in
    English. This describes the upstream product: a component that is not in the
    component registry cannot be built on this platform."""
    hits = langflow_docs.search(query)
    if not hits:
        return f"Nothing in the Langflow documentation snapshot matched '{query}'."
    return json.dumps(hits, indent=1, ensure_ascii=False)


@tool
def search_automation_guide(query: str) -> str:
    """Search the FAI Guide, the reference of the automation platform
    (F-Automation, stg-orch.abafusion.ai/automation): which documented node fits
    a job (triggers, actions and connectors, AI, orchestration), with its goal,
    configuration, expected result and pitfalls. Write the query in English."""
    hits = fai_guide.search(query, limit=4)
    if not hits:
        return f"No documented automation node matched '{query}'."
    return "\n\n".join(fai_guide.section_text(h) for h in hits)


@tool
def lookup_automation_node(name: str) -> str:
    """Everything known about one automation node, by its node name (e.g.
    'postgres-action', 'if-else', 'mqtt-publish') or its guide title (e.g.
    'Webhook Trigger'): guide section, ports, and parameters as published
    workflows set them."""
    key = fai_guide.GUIDE_NODES.get(name, name).strip().lower()
    spec = automation.spec(key)
    if spec is None:
        near = [n for n in automation.palette() if key in n][:10]
        return f"No automation node '{name}'." + (f" Close names: {', '.join(near)}" if near else "")
    guide = fai_guide.node(key)
    parts = [automation.port_table([key])]
    if guide:
        parts.append(fai_guide.section_text(guide, max_chars=3000))
    else:
        parts.append(f"Not in the FAI Guide (palette group: {spec['group'] or 'unknown'}).")
    return "\n\n".join(parts)


@tool
def list_automation_examples() -> str:
    """The published automation workflows Dalila learns from, with their trigger
    and node chain."""
    from kb.patterns import all_cards

    cards = [c for c in all_cards() if c.get("platform") == "automation"]
    if not cards:
        return "No automation workflow is published yet."
    return "\n".join(f"- {c['name']}: {' -> '.join(c['chain'][:15])}" for c in cards)


KB_TOOLS = [
    lookup_component,
    find_components,
    component_catalog,
    components_by_port,
    list_flow_templates,
    get_flow_template,
    explain_flow_template,
    search_platform_docs,
    search_langflow_docs,
    search_automation_guide,
    lookup_automation_node,
    list_automation_examples,
]
