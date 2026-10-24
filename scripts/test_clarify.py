"""Clarify-gate checks against the live model.

    python scripts/test_clarify.py

Dalila must ask before building when the spec is thin, build straight away
when it is complete, carry the answers into the build, honour "ok", stop asking
after MAX_CLARIFY_ROUNDS rounds, and ask in the user's language.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

fixtures.require_marketplace()

from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402

from app.agents.hierarchy import MAX_CLARIFY_ROUNDS, build_flow_graph, clarify  # noqa: E402

GRAPH = build_flow_graph()

DETAILED = (
    "Build a flow started by a webhook that receives a support ticket as JSON with the "
    "fields subject and body. Classify the ticket as 'billing' or 'technical'. For billing, "
    "write a reply asking the customer for their invoice number; for technical, ask for the "
    "error log. Return JSON with the fields category and follow_up_question to the caller "
    "through the orchestrator callback. No external systems, databases or emails are involved."
)
ANSWERS = (
    "It is started by a webhook receiving JSON {subject, body}. Categories: billing and "
    "technical. Billing: ask for the invoice number. Technical: ask for the error log. "
    "Output JSON {category, follow_up_question} returned to the caller. No external systems."
)


def turn(thread: str, text: str):
    config = {"configurable": {"thread_id": thread}}
    visited = []
    for chunk in GRAPH.stream(
        {"messages": [HumanMessage(content=text)], "forced_route": None},
        config=config,
        stream_mode="updates",
    ):
        visited.extend(chunk)
    return visited, GRAPH.get_state(config).values


def asked(visited, state) -> bool:
    return "clarify" in visited and "planner" not in visited and bool(state.get("awaiting_answers"))


def built(visited, state) -> bool:
    return "planner" in visited and "assembler" in visited and bool(state.get("flow_json"))


def n_questions(state) -> int:
    return len(re.findall(r"^\d+\. ", state["messages"][-1].content, re.MULTILINE))


def check(label, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {label}{('  ' + detail) if detail else ''}")
    return 0 if ok else 1


def main() -> int:
    failures = 0

    print("[1] vague request asks first")
    visited, st = turn("clarify-vague", "Build me a flow for my project.")
    failures += check("asked, did not build", asked(visited, st), " -> ".join(visited))
    failures += check("1 to 5 numbered questions", 1 <= n_questions(st) <= 5, f"{n_questions(st)} questions")
    print("   " + st["messages"][-1].content.replace("\n", "\n   "))

    print("\n[2] detailed spec builds straight away")
    visited, st = turn("clarify-detailed", DETAILED)
    failures += check("built without questions", built(visited, st), f"confidence {st.get('confidence')}")
    reply = st["messages"][-1].content
    failures += check("reply opens with the bold confidence line", reply.lstrip().startswith("**"), reply[:60])

    print("\n[3] answers are carried into the build")
    visited, st = turn("clarify-answers", "Build me a flow that triages support tickets.")
    failures += check("asked first", asked(visited, st))
    visited, st = turn("clarify-answers", ANSWERS)
    if asked(visited, st):  # a second round is allowed; accept the defaults
        visited, st = turn("clarify-answers", "ok")
    failures += check("built after the answers", built(visited, st), f"confidence {st.get('confidence')}")
    brief = (st.get("brief") or "").lower()
    failures += check("brief carries the answers", "invoice" in brief and "error log" in brief)

    print("\n[4] 'ok' accepts the suggested defaults")
    visited, st = turn("clarify-ok", "Build me an assistant flow for our HR team.")
    failures += check("asked first", asked(visited, st))
    visited, st = turn("clarify-ok", "ok")
    failures += check("built on 'ok'", built(visited, st))
    failures += check("defaults recorded as assumptions", bool(st.get("assumptions")), f"{len(st.get('assumptions') or [])} assumptions")
    print("   reply: " + st["messages"][-1].content[:400].replace("\n", "\n   "))

    print(f"\n[5] stops asking after {MAX_CLARIFY_ROUNDS} rounds")
    vague = {
        "messages": [HumanMessage(content="Build me a flow."), AIMessage(content="1. What should it do?")],
        "dialog_start": 0,
        "clarify_round": MAX_CLARIFY_ROUNDS,
        "language": "English",
    }
    result = clarify(vague)
    failures += check("ready at the round cap", result.get("awaiting_answers") is False and bool(result.get("brief")),
                      f"confidence {result.get('confidence')}")

    print("\n[6] questions come in the user's language (Darija)")
    visited, st = turn("clarify-darija", "3afak swbi liya flow l project dyali")
    failures += check("asked, did not build", asked(visited, st), st.get("language") or "")
    print("   " + st["messages"][-1].content.replace("\n", "\n   "))

    print("\n" + ("all clarify checks passed" if not failures else f"{failures} check(s) failed"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
