"""Snapshot the Langflow documentation into kb/data/langflow_docs.json.

    python scripts/fetch_langflow_docs.py

The agents read this snapshot at runtime instead of fetching the website: it is
fast, works offline, behaves the same on every deploy, and nothing a web page
says can change at runtime. Re-run the script to refresh it. The pages come from
docs.langflow.org (Langflow is MIT-licensed), pinned to the oldest archived
release (the platform runs Langflow 1.7, whose docs are not archived): concepts,
flows, agents, MCP, core components and the bundles, whose components are all
buildable now (kb/data/platform_components.json). API reference, deployment and
contribution pages are skipped: they do not help design a flow.
"""

import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://docs.langflow.org"
OUT = Path(__file__).resolve().parent.parent / "kb" / "data" / "langflow_docs.json"
USER_AGENT = "Dalila-KB-snapshot/1.0 (internal documentation snapshot)"
DELAY = 0.4  # seconds between requests
MAX_CHUNK = 1400

# Slugs and pages both come from this archived release (slugs differ between
# releases). The oldest one docs.langflow.org keeps, closest to Langflow 1.7.
SITEMAP_VERSION = "1.9.0"
SKIP_PREFIXES = (
    "api-", "API-Reference", "contributing-", "deployment-",
    "integrations-", "release-notes", "enterprise-", "luna", "extensions-",
    "lfx-", "macos-support", "security", "jwt-authentication", "observability-",
    "logging", "traces", "policies", "mock-data", "configuration-cli",
    "configuration-custom-database", "flow-devops-sdk", "typescript-client",
    "install-custom-dependencies", "get-started-installation", "troubleshoot",
    "environment-variables", "workflow-api", "langflow-assistant",
)

SKIP_TAGS = {"script", "style", "svg", "button", "nav", "footer", "aside", "noscript"}
SKIP_CLASSES = ("breadcrumbs", "pagination-nav", "theme-doc-footer", "hash-link", "theme-last-updated")
BLOCK_TAGS = {"p", "li", "tr", "blockquote", "div", "ul", "ol", "table", "br", "section"}


def get(url: str) -> str | None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as res:
            return res.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


class Article(HTMLParser):
    """Pull the readable text out of a Docusaurus page's <article>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_article = False
        self.skip_depth = 0
        self.skip_stack: list[str] = []
        self.blocks: list[tuple[str, str]] = []  # (kind, text); kind is h1..h4, code or text
        self.buf: list[str] = []
        self.kind = "text"
        self.in_pre = False

    def _flush(self):
        text = re.sub(r"[ \t]+", " ", "".join(self.buf)).strip().replace("​", "")
        self.buf = []
        if text:
            if self.kind == "code":
                text = text[:600]
            self.blocks.append((self.kind, text))
        self.kind = "text"

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class") or ""
        if tag == "article":
            self.in_article = True
            return
        if not self.in_article:
            return
        if self.skip_depth or tag in SKIP_TAGS or any(c in classes for c in SKIP_CLASSES):
            if tag not in ("br", "img", "hr", "input"):
                self.skip_depth += 1
                self.skip_stack.append(tag)
            return
        if re.fullmatch(r"h[1-4]", tag):
            self._flush()
            self.kind = tag
        elif tag == "pre":
            self._flush()
            self.kind = "code"
            self.in_pre = True
        elif tag in ("td", "th"):
            self.buf.append(" | ")
        elif tag in BLOCK_TAGS and not self.in_pre:
            self._flush()

    def handle_endtag(self, tag):
        if tag == "article":
            self._flush()
            self.in_article = False
            return
        if not self.in_article:
            return
        if self.skip_depth:
            if self.skip_stack and self.skip_stack[-1] == tag:
                self.skip_stack.pop()
                self.skip_depth -= 1
            return
        if re.fullmatch(r"h[1-4]", tag) or tag == "pre":
            self._flush()
            self.in_pre = False
        elif tag in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self.in_article and not self.skip_depth:
            self.buf.append(data)


def chunks_of(url: str, html: str) -> list[dict]:
    parser = Article()
    parser.feed(html)
    title = next((t for k, t in parser.blocks if k == "h1"), url.rsplit("/", 1)[-1])
    out: list[dict] = []
    heading, body = title, []

    def emit():
        text = "\n".join(body).strip()
        while text:
            piece = text[:MAX_CHUNK]
            if len(text) > MAX_CHUNK and "\n" in piece:
                piece = piece[: piece.rfind("\n")]
            out.append({"url": url, "page": title, "heading": heading, "text": piece.strip()})
            text = text[len(piece):].strip()

    for kind, text in parser.blocks:
        if kind in ("h2", "h3", "h4"):
            emit()
            heading, body = text, []
        elif kind == "code":
            body.append(f"```\n{text}\n```")
        elif kind != "h1":
            body.append(text)
    emit()
    return [c for c in out if len(c["text"]) > 40]


def slugs() -> list[str]:
    sitemap = get(f"{BASE}/sitemap.xml") or ""
    found = re.findall(rf"<loc>{re.escape(BASE)}/{re.escape(SITEMAP_VERSION)}/([^<]+)</loc>", sitemap)
    return sorted({s for s in found if not s.startswith(SKIP_PREFIXES)})


def main() -> int:
    pages = slugs()
    if not pages:
        print("Could not read the sitemap; nothing written.")
        return 1
    print(f"{len(pages)} candidate pages")
    chunks: list[dict] = []
    kept = 0
    for slug in pages:
        url = f"{BASE}/{SITEMAP_VERSION}/{slug}"
        html = get(url)
        time.sleep(DELAY)
        if html is None:
            continue
        page_chunks = chunks_of(url, html)
        if page_chunks:
            kept += 1
            chunks.extend(page_chunks)
            print(f"  {slug}: {len(page_chunks)} chunks")
    snapshot = {
        "source": BASE,
        "version": SITEMAP_VERSION,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "license": "Langflow documentation, MIT License (https://github.com/langflow-ai/langflow)",
        "chunks": chunks,
    }
    OUT.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{kept} pages, {len(chunks)} chunks, {OUT.stat().st_size // 1024} KB -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
