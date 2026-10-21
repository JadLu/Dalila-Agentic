"""Tier 3: documentation search over the platform guide.

The guide is ~8KB of headed Markdown, so section-level keyword scoring beats a
vector store here: no embedding calls, no index to rebuild, deterministic
results. Swap in embeddings only if the corpus grows past a few hundred KB.
"""

import re
from functools import lru_cache
from pathlib import Path

GUIDE_PATH = (
    Path(__file__).resolve().parent.parent / "context" / "guide_plateforme_agentic_ai.md"
)

# French stopwords plus a few English ones; the guide is written in French.
STOPWORDS = {
    "les", "des", "une", "un", "le", "la", "de", "du", "et", "ou", "en", "dans",
    "pour", "par", "sur", "avec", "vos", "votre", "que", "qui", "est", "sont",
    "ce", "cette", "aux", "au", "the", "a", "an", "of", "to", "in", "for", "and",
    "is", "are", "how", "what", "do", "i", "can", "with", "on",
}


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-zà-ÿ0-9_-]+", text.lower()) if t not in STOPWORDS and len(t) > 2]


@lru_cache(maxsize=1)
def _sections() -> list[dict]:
    """Split the guide into sections at Markdown headings."""
    if not GUIDE_PATH.exists():
        return []
    lines = GUIDE_PATH.read_text(encoding="utf-8").splitlines()
    sections: list[dict] = []
    current = {"heading": "Introduction", "level": 1, "lines": []}

    for line in lines:
        match = re.match(r"^(#{1,4})\s+(.*)", line)
        if match:
            if current["lines"]:
                sections.append(current)
            current = {
                "heading": match.group(2).strip(),
                "level": len(match.group(1)),
                "lines": [],
            }
        else:
            current["lines"].append(line)
    if current["lines"]:
        sections.append(current)

    for section in sections:
        section["text"] = "\n".join(section["lines"]).strip()
        section["tokens"] = set(_tokenize(f"{section['heading']} {section['text']}"))
    return [s for s in sections if s["text"]]


def search_docs(query: str, limit: int = 3, max_chars: int = 1200) -> list[dict]:
    """Rank guide sections against the query; heading matches weigh double."""
    sections = _sections()
    if not sections:
        return [{"heading": "unavailable", "excerpt": f"Guide not found at {GUIDE_PATH}", "score": 0}]

    terms = _tokenize(query)
    if not terms:
        return []

    scored = []
    for section in sections:
        heading_tokens = set(_tokenize(section["heading"]))
        score = sum(2 if t in heading_tokens else 1 for t in terms if t in section["tokens"])
        if score:
            scored.append((score, section))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["heading"]))
    return [
        {
            "heading": section["heading"],
            "excerpt": section["text"][:max_chars],
            "score": score,
        }
        for score, section in scored[:limit]
    ]


def guide_outline() -> list[str]:
    return [f"{'  ' * (s['level'] - 1)}{s['heading']}" for s in _sections()]
