"""Tier 2b: pattern cards, the compact view of real flows that the model reads.

A raw export is 140-520 KB, almost all of it embedded component code, so no
model ever sees one. Each published marketplace flow (kb/store.py) is
reduced to a card of a few hundred words: what it is for, its component chain,
its wiring, which structural features it uses (router, parallel branches,
retrieval, agent tools, sub-flows) and short excerpts of its prompts.

The planner and matcher get the one or two closest cards as patterns to adapt,
never as templates: the flow is still designed for the request in front of
them. Ranking reuses the docs search's rarity-weighted keyword scoring.
"""

import math
import re

from kb.assembler import _layer_nodes
from kb.langflow_docs import _tokenize

PROMPT_FIELDS = (
    "system_prompt", "template", "prompt", "instructions", "system_message",
    "repair_prompt",
)
EXCERPT_CHARS = 400
ENTRY_TYPES = {"ChatInput", "Webhook", "TextInput"}
EXIT_TYPES = {"ChatOutput", "TextOutput", "OrchestratorCallback"}
ROUTER_TYPES = {"SmartRouter", "ConditionalRouter", "If-Else"}
MIN_SCORE = 4.0  # below it a card matched on incidental words only
RUNNER_UP_RATIO = 0.5
# Words every flow shares (any flow has a chat or a model): matching on them
# makes a plain summarizer look like the Translator.
GENERIC_WORDS = {
    "chat", "input", "output", "language", "model", "models", "text", "user", "users",
    "message", "messages", "assistant", "llm", "data", "request", "response", "answer",
    "step", "steps", "node", "nodes", "chatinput", "chatoutput", "languagemodelcomponent",
    "openroutercomponent", "openrouter",
}


def _terms(text: str) -> set[str]:
    return set(_tokenize(text)) - GENERIC_WORDS

# Plain-English words for each feature, so an English query finds a card whose
# prompts are written in French.
FEATURE_WORDS = {
    "router": "router routing route categories classify dispatch conditional if-else",
    "parallel": "parallel branches fan-out experts several agents concurrently council",
    "retrieval": "retrieval rag vector store embeddings search documents knowledge base policy",
    "agent_tools": "agent tools tool-calling function calling",
    "subflows": "sub-flow run flow orchestrator manager delegate multi-flow hierarchy",
    "http": "http api request external system call rest",
    "webhook": "webhook api trigger external system",
    "chat": "chat assistant conversation user",
    "file_input": "file document upload pdf read",
}


def _features(ir: dict, types_by_id: dict[str, str]) -> list[str]:
    types = set(types_by_id.values())
    feats = set()
    # Not "Router" in the name: OpenRouterComponent is a model provider.
    if types & ROUTER_TYPES:
        feats.add("router")
    targets: dict[str, set[str]] = {}
    for e in ir["edges"]:
        # A model or embedding provider feeding several consumers is shared
        # configuration, not a branch.
        if {"LanguageModel", "Embeddings", "Tool"} & set(e.get("types") or []):
            continue
        targets.setdefault(e["source"], set()).add(e["target"])
    if any(len(t) > 1 and types_by_id[s] not in ROUTER_TYPES for s, t in targets.items()):
        feats.add("parallel")
    if any(k in t for t in types for k in ("Chroma", "Vector", "Embedding", "Knowledge", "FAISS", "Pinecone")):
        feats.add("retrieval")
    if any(e["target_field"] == "tools" for e in ir["edges"]):
        feats.add("agent_tools")
    if "RunFlow" in types:
        feats.add("subflows")
    if "APIRequest" in types:
        feats.add("http")
    if "Webhook" in types:
        feats.add("webhook")
    if "ChatInput" in types:
        feats.add("chat")
    if "File" in types:
        feats.add("file_input")
    return sorted(feats)


# Card text is written by flow authors and ends up in planner prompts: keep it
# one plain line, without control characters or anything that looks like a
# prompt section marker.
_UNSAFE = re.compile(r"[\x00-\x1f\x7f]|```|<\/?[A-Za-z_][^>]{0,40}>")


def plain(text: str) -> str:
    return " ".join(_UNSAFE.sub(" ", text).split())


def _prompts(node: dict) -> list[str]:
    out = []
    for field in PROMPT_FIELDS:
        value = (node.get("params") or {}).get(field)
        if isinstance(value, str) and len(value.strip()) > 20:
            text = plain(value)
            out.append(f"{field}: {text[:EXCERPT_CHARS]}{'…' if len(text) > EXCERPT_CHARS else ''}")
    routes = (node.get("params") or {}).get("routes")
    if isinstance(routes, list):
        cats = [r.get("route_category") for r in routes if isinstance(r, dict) and r.get("route_category")]
        if cats:
            out.append(plain(f"routes: {', '.join(map(str, cats))}")[:EXCERPT_CHARS])
    return out


def build_card(ir: dict, registry: dict, source: str) -> dict:
    """The model-facing summary of one harvested flow IR."""
    types_by_id = {n["id"]: n["type"] for n in ir["nodes"]}
    names = {n["id"]: n.get("display_name") or n["type"] for n in ir["nodes"]}
    layers = _layer_nodes(list(types_by_id), ir["edges"])
    ordered = sorted(ir["nodes"], key=lambda n: (layers.get(n["id"], 0), n["id"]))
    prompts = []
    for n in ordered:
        for p in _prompts(n):
            prompts.append(f"[{names[n['id']]}] {p}")
    return {
        "id": f"{source}:{ir['slug']}",
        "source": source,
        "name": plain(str(ir["name"]))[:120],
        "description": plain(ir.get("description") or "")[:600],
        "features": _features(ir, types_by_id),
        "components": sorted(set(types_by_id.values())),
        "chain": [f"{names[n['id']]} ({n['type']})" for n in ordered],
        "wiring": [
            f"{names[e['source']]}.{e['source_output']} -> {names[e['target']]}.{e['target_field']}"
            for e in ir["edges"]
        ],
        "prompts": prompts[:8],
        "entry": sorted(t for t in set(types_by_id.values()) if t in ENTRY_TYPES),
        "exit": sorted(t for t in set(types_by_id.values()) if t in EXIT_TYPES),
        "buildable": all(t in registry for t in types_by_id.values()),
    }


def card_text(card: dict) -> str:
    """How a card is shown to the planner and matcher."""
    lines = [f"Pattern \"{plain(card['name'])[:120]}\" ({card['id']})"]
    if card.get("description"):
        lines.append(f"  purpose: {plain(card['description'])[:600]}")
    lines.append(f"  features: {', '.join(card['features']) or 'linear chain'}")
    lines.append(f"  chain: {' -> '.join(card['chain'][:40])}")
    lines.append("  wiring:")
    lines += [f"    {w}" for w in card["wiring"][:20]]
    if card["prompts"]:
        lines.append("  logic style:" if card.get("platform") == "automation" else "  prompt style:")
        lines += [f"    {p}" for p in card["prompts"]]
    return "\n".join(lines)


def _search_text(card: dict) -> tuple[str, str]:
    from kb import automation

    words = automation.FEATURE_WORDS if card.get("platform") == "automation" else FEATURE_WORDS
    title = f"{card['name']} {' '.join(card['components'])} {' '.join(card['features'])}"
    body = " ".join(
        [card.get("description", ""), " ".join(card["chain"]), " ".join(card["prompts"])]
        + [words.get(f, "") for f in card["features"]]
    )
    return title, body


def all_cards() -> list[dict]:
    """A card per published marketplace flow."""
    from kb import store

    return list(store.snapshot().cards)


def search(query: str, limit: int = 2, cards: list[dict] | None = None,
           platform: str = "agentic") -> list[dict]:
    """The cards closest to the query, buildable ones of that platform only
    (agentic flows and automation workflows never teach each other)."""
    pool = [c for c in (cards if cards is not None else all_cards())
            if c.get("buildable") and c.get("platform", "agentic") == platform]
    terms = _terms(query)
    if not terms or not pool:
        return []
    indexed = []
    doc_freq: dict[str, int] = {}
    for card in pool:
        title, body = _search_text(card)
        t_tokens, b_tokens = _terms(title), _terms(body)
        indexed.append((card, t_tokens, b_tokens))
        for tok in t_tokens | b_tokens:
            doc_freq[tok] = doc_freq.get(tok, 0) + 1
    idf = {t: math.log(1 + len(pool) / n) for t, n in doc_freq.items()}
    scored = []
    for card, t_tokens, b_tokens in indexed:
        score = sum(
            (3 if t in t_tokens else 1) * idf.get(t, 0.0)
            for t in terms if t in t_tokens or t in b_tokens
        )
        if score:
            scored.append((score, card))
    scored.sort(key=lambda pair: -pair[0])
    # A weak match teaches nothing and pulls the design toward an unrelated flow:
    # a simple request gets no pattern at all, and a runner-up must be close.
    if not scored or scored[0][0] < MIN_SCORE:
        return []
    best = scored[0][0]
    return [dict(card, score=round(score, 2)) for score, card in scored[:limit]
            if score >= best * RUNNER_UP_RATIO]
