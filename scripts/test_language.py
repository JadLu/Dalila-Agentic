"""Language-detection checks against the live model.

    python scripts/test_language.py

Replies must come back in the language the user typed, including an Arabic
dialect written in Latin letters, even when attached documents are French.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

fixtures.require_marketplace()

from langchain_core.messages import HumanMessage  # noqa: E402

from app.agents.hierarchy import supervisor  # noqa: E402

FRENCH_SPEC = (
    "\n\n### File: spec.md\n\nLorsque un ticket client arrive, le système doit déterminer "
    "s'il s'agit d'un problème de facturation ou d'un problème technique, puis répondre "
    "au client avec la question de suivi appropriée."
)
DARIJA = "3afak swbi liya hed flow dial hed project"

CASES = [
    # (label, typed text, forced route, previous language, words that must appear)
    ("darija, latin letters", DARIJA, None, None, ("darija", "moroccan", "latin")),
    ("darija + French attachment", DARIJA + FRENCH_SPEC, None, None, ("darija", "moroccan")),
    ("darija, forced Build mode", DARIJA + FRENCH_SPEC, "design", None, ("darija", "moroccan")),
    ("french", "Peux-tu construire un flow pour traiter les tickets clients ?", None, None, ("french",)),
    ("english", "Can you build a flow that triages support tickets?", None, None, ("english",)),
    ("arabic script", "ممكن تبني لي فلو لمعالجة تذاكر الدعم", None, None, ("arabic",)),
    ("neutral 'ok' keeps previous", "ok", None, "Moroccan Arabic (Darija) written in Latin letters", ("darija", "moroccan")),
]


def main() -> int:
    failures = 0
    for label, text, forced, previous, needles in CASES:
        state = {"messages": [HumanMessage(content=text)], "forced_route": forced}
        if previous:
            state["language"] = previous
        got = supervisor(state)["language"]
        ok = any(n in got.lower() for n in needles)
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {label}: {got}")
    print("\n" + ("all language checks passed" if not failures else f"{failures} check(s) failed"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
