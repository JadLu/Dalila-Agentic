"""The FAI Guide: the automation platform's node reference (Fusion AI Academy).

kb/data/fai_guide.md documents 35 nodes of F-Automation in depth, each in the
same parts: goal, when to use, typical workflows, a reference flow, the
Configuration table, the expected result, the Watch out table and real-world use
cases. It is the source of truth for what a documented node does and what can go
wrong with it; the published automation flows (kb/store.py) show how the nodes
are really wired and configured.

The guide names nodes by their palette title ("Webhook Trigger"); an export
stores the node's name ("webhook"). GUIDE_NODES maps one to the other, checked
against the platform's palette (kb/data/automation_palette.json).
"""

import math
import re
from functools import lru_cache
from pathlib import Path

from kb.langflow_docs import _tokenize

GUIDE_PATH = Path(__file__).resolve().parent / "data" / "fai_guide.md"

# Guide title -> node name in an export (data.name).
GUIDE_NODES = {
    "Manual Trigger": "manual-trigger",
    "Cron": "cron",
    "Interval": "interval",
    "Webhook Trigger": "webhook",
    "Gmail — New Message Trigger": "gmail-trigger",
    "Google Sheets — New Rows Trigger": "google-sheets-trigger",
    "Google Drive — New File Trigger": "google-drive-trigger",
    "MQTT Trigger": "mqtt-trigger",
    "Slack Trigger": "slack-trigger",
    "WebSocket Trigger": "websocket-trigger",
    "Respond to Webhook": "respond-to-webhook",
    "HTTP Request": "http-request",
    "Google Sheets — Values": "google-sheets-values",
    "Google Docs": "google-docs",
    "Google Forms": "google-forms",
    "GoFile Upload File": "go-file-upload-file",
    "Al Bayane RSS Feed": "al-bayane",
    "MongoDB Query": "cosmos-mongo-query",
    "MongoDB Action": "mongodb-action",
    "Postgres Action": "postgres-action",
    "MQTT Publish": "mqtt-publish",
    "Slack Action": "slack-action",
    "Discord Action": "discord-action",
    "WebSocket Send": "websocket-send",
    "IDoc to JSON Converter": "edi-idoc-to-json",
    "Agent": "agent",
    "OpenAI LLM": "openai-llm",
    "Google LLM": "google-llm",
    "Filter": "filter",
    "Switch": "switch",
    "Merge": "merge",
    "Function": "function",
    "Throttle Time": "throttle-time",
    "Parse Base64": "parse-base64",
    "If-Else": "if-else",
}

_HEADING = re.compile(r"^## #(\d+) (.+?) \((\S+) · (\w+)\)\s*$", re.MULTILINE)
_FIELD = re.compile(r"^\*\*(.+?):\*\*\s*(.*)$")


def _table(lines: list[str]) -> list[tuple[str, str]]:
    rows = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and not set(cells[0]) <= {"-", ":", " "} and cells[0] not in ("Parameter", "Check"):
            rows.append((cells[0], cells[1]))
    return rows


def _parse_section(number: int, title: str, category: str, level: str, body: str) -> dict:
    entry = {
        "number": number, "title": title, "node": GUIDE_NODES.get(title), "category": category,
        "level": level, "goal": "", "when": "", "workflows": [], "reference_flow": "",
        "config": [], "expected": "", "watch_out": [], "use_cases": "",
    }
    current, block = None, []

    def flush():
        if current == "config":
            entry["config"] = _table(block)
        elif current == "watch_out":
            entry["watch_out"] = _table(block)
        elif current == "workflows":
            entry["workflows"] = [b.lstrip("- ").strip() for b in block if b.strip().startswith("-")]

    for line in body.splitlines():
        found = _FIELD.match(line)
        if found:
            flush()
            label, rest = found.group(1).lower(), found.group(2).strip()
            current, block = None, []
            if label == "goal":
                entry["goal"] = rest
            elif label == "when to use":
                entry["when"] = rest
            elif label == "typical workflows":
                current = "workflows"
            elif label == "reference flow":
                entry["reference_flow"] = rest
            elif label == "configuration":
                current = "config"
            elif label == "expected result":
                entry["expected"] = rest
            elif label == "watch out":
                current = "watch_out"
            elif label == "real-world use cases":
                entry["use_cases"] = rest
            continue
        if current:
            block.append(line)
    flush()
    return entry


@lru_cache(maxsize=1)
def nodes() -> dict[str, dict]:
    """Every documented node, keyed by its node name (data.name)."""
    text = GUIDE_PATH.read_text(encoding="utf-8")
    heads = list(_HEADING.finditer(text))
    out = {}
    for i, head in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        # The full guide repeats each category file; the first copy is enough.
        entry = _parse_section(int(head.group(1)), head.group(2).strip(), head.group(3),
                               head.group(4), text[head.end():end])
        if entry["node"] and entry["node"] not in out:
            out[entry["node"]] = entry
    return out


def node(name: str) -> dict | None:
    return nodes().get(name)


def watch_out(name: str) -> list[str]:
    entry = node(name)
    return [f"{check}: {why}" for check, why in entry["watch_out"]] if entry else []


def summary_line(entry: dict) -> str:
    """One line for a planner palette."""
    return f"{entry['node']} ({entry['title']}, {entry['category']}): {entry['goal']}"


def section_text(entry: dict, max_chars: int = 1400) -> str:
    """A documented node as reference text for the planner and matcher."""
    parts = [
        f"[{entry['title']} — node '{entry['node']}', {entry['category']}, guide #{entry['number']:02d}]",
        f"Goal: {entry['goal']}",
        f"When to use: {entry['when']}",
    ]
    if entry["reference_flow"]:
        parts.append(f"Reference flow: {entry['reference_flow']}")
    if entry["config"]:
        parts.append("Configuration: " + "; ".join(f"{k} = {v}" for k, v in entry["config"]))
    if entry["expected"]:
        parts.append(f"Expected result: {entry['expected']}")
    if entry["watch_out"]:
        parts.append("Watch out: " + "; ".join(f"{k}: {v}" for k, v in entry["watch_out"]))
    return "\n".join(parts)[:max_chars]


@lru_cache(maxsize=1)
def _index() -> tuple[list[tuple[dict, set, set]], dict[str, float]]:
    docs = []
    freq: dict[str, int] = {}
    for entry in nodes().values():
        title = set(_tokenize(f"{entry['title']} {entry['node']}"))
        body = set(_tokenize(" ".join([
            entry["goal"], entry["when"], " ".join(entry["workflows"]), entry["reference_flow"],
            entry["use_cases"], " ".join(k for k, _ in entry["config"]),
        ])))
        docs.append((entry, title, body))
        for tok in title | body:
            freq[tok] = freq.get(tok, 0) + 1
    idf = {t: math.log(1 + len(docs) / n) for t, n in freq.items()}
    return docs, idf


def search(query: str, limit: int = 6) -> list[dict]:
    """Documented nodes ranked by keyword overlap with the query."""
    docs, idf = _index()
    terms = set(_tokenize(query))
    scored = []
    for entry, title, body in docs:
        score = sum((3 if t in title else 1) * idf.get(t, 0.0) for t in terms if t in title or t in body)
        if score:
            scored.append((score, entry))
    scored.sort(key=lambda pair: -pair[0])
    return [entry for _, entry in scored[:limit]]
