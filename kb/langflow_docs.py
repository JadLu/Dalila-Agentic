"""Tier 3b: the Langflow documentation snapshot (docs.langflow.org).

ABA Fusion is built on Langflow, so Langflow's own docs are the best source for
what a component is for and how it is normally wired. The snapshot is produced by
scripts/fetch_langflow_docs.py and read from disk: no network call at runtime.
It describes the upstream product, not this platform's contract; the component
registry and the linter stay authoritative for what can actually be built.

Ranking is keyword scoring weighted by how rare each term is (a BM25-style
inverse document frequency) with boosts for page and heading matches. At ~700
short chunks that beats a vector store: no embedding calls, no index to rebuild.
"""

import json
import math
import re
from functools import lru_cache
from pathlib import Path

SNAPSHOT_PATH = Path(__file__).resolve().parent / "data" / "langflow_docs.json"

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "are", "you",
    "your", "can", "how", "what", "use", "using", "when", "will", "have", "has",
    "not", "any", "all", "its", "one", "also", "then", "than", "which", "flow",
    "flows", "langflow", "component", "components",
}


def _tokenize(text: str) -> list[str]:
    return [
        t for t in re.findall(r"[a-z0-9][a-z0-9_-]+", text.lower())
        if t not in STOPWORDS and len(t) > 2
    ]


@lru_cache(maxsize=1)
def _index() -> dict:
    if not SNAPSHOT_PATH.exists():
        return {"chunks": [], "idf": {}, "meta": {}}
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    chunks = snapshot["chunks"]
    doc_freq: dict[str, int] = {}
    for chunk in chunks:
        chunk["body_tokens"] = set(_tokenize(chunk["text"]))
        chunk["title_tokens"] = set(_tokenize(f"{chunk['page']} {chunk['heading']}"))
        for token in chunk["body_tokens"] | chunk["title_tokens"]:
            doc_freq[token] = doc_freq.get(token, 0) + 1
    total = len(chunks)
    idf = {t: math.log(1 + total / n) for t, n in doc_freq.items()}
    meta = {k: v for k, v in snapshot.items() if k != "chunks"}
    return {"chunks": chunks, "idf": idf, "meta": meta}


def available() -> bool:
    return bool(_index()["chunks"])


def snapshot_info() -> dict:
    return _index()["meta"]


def search(query: str, limit: int = 4, max_chars: int = 900) -> list[dict]:
    """Best-matching documentation chunks, at most two per page."""
    index = _index()
    terms = set(_tokenize(query))
    if not terms or not index["chunks"]:
        return []

    scored = []
    for chunk in index["chunks"]:
        score = 0.0
        for term in terms:
            weight = index["idf"].get(term, 0.0)
            if term in chunk["title_tokens"]:
                score += 3 * weight
            elif term in chunk["body_tokens"]:
                score += weight
        if score:
            scored.append((score, chunk))
    scored.sort(key=lambda pair: -pair[0])

    results: list[dict] = []
    per_page: dict[str, int] = {}
    for score, chunk in scored:
        if per_page.get(chunk["url"], 0) >= 2:
            continue
        per_page[chunk["url"]] = per_page.get(chunk["url"], 0) + 1
        results.append(
            {
                "page": chunk["page"],
                "heading": chunk["heading"],
                "url": chunk["url"],
                "excerpt": chunk["text"][:max_chars],
                "score": round(score, 2),
            }
        )
        if len(results) >= limit:
            break
    return results
