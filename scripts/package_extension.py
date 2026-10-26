"""Zip the extension with the deployed server URL baked in.

    python scripts/package_extension.py https://your-app.up.railway.app

Writes dist/dalila-extension.zip. Users unzip it, load it unpacked (or you
upload the zip to the Chrome Web Store) and only have to paste their token.
"""

import json
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "extension"
OUT = ROOT / "dist" / "dalila-extension.zip"
LOCAL_URL = "http://127.0.0.1:8000"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    url = sys.argv[1].rstrip("/")
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.netloc:
        print("The server URL must be https://..., e.g. https://your-app.up.railway.app")
        return 1

    manifest = json.loads((SRC / "manifest.json").read_text(encoding="utf-8"))
    # The Store refuses the upload past this length.
    if len(manifest.get("description", "")) > 132:
        print(f"manifest description is {len(manifest['description'])} characters; the Store allows 132")
        return 1
    # Ship only the hosts the released extension talks to: the platform and this
    # one server. The local-dev entries and the *.up.railway.app wildcard are for
    # development, and the Chrome Web Store review rejects unneeded permissions.
    dev_hosts = {"http://127.0.0.1:8000/*", "http://localhost:8000/*", "https://*.up.railway.app/*"}
    hosts = [h for h in manifest["host_permissions"] if h not in dev_hosts]
    manifest["host_permissions"] = [f"{url}/*"] + hosts

    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(SRC.rglob("*")):
            if not path.is_file():
                continue
            name = path.relative_to(SRC).as_posix()
            if name == "manifest.json":
                data = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
            elif name in ("options.js", "background.js"):
                text = path.read_text(encoding="utf-8")
                if LOCAL_URL not in text:
                    print(f"warning: default server URL not found in {name}")
                data = text.replace(LOCAL_URL, url).encode("utf-8")
            else:
                data = path.read_bytes()
            zf.writestr(name, data)
    print(f"Wrote {OUT} with server URL {url}")
    print(f"Hosts: {manifest['host_permissions']}")
    print(f"Version {manifest['version']}: the Store rejects an upload whose version is not "
          "higher than the published one, so bump it in extension/manifest.json first.")
    if "icons" not in manifest:
        print("warning: manifest has no icons; the Chrome Web Store needs a 128x128 icon.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
