"""
Embeds mockup-data.json into kai-panel-v6.html as an inline <script id="kai-data">
JSON block, so the mockup works when opened directly via file:// (no fetch(),
no CORS issues, no local server needed).

Run generate_mockup_data.py first to (re)produce mockup-data.json, then run
this to bake it into the HTML:

    cd ~/agentic-os
    uv run python .superpowers/brainstorm/25377-1783851094/content/generate_mockup_data.py
    python3 .superpowers/brainstorm/25377-1783851094/content/inject_mockup_data.py

One-time snapshot for design review — re-run both steps to refresh if it goes
stale. Does not touch anything outside this content/ directory.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).parent
DATA_PATH = HERE / "mockup-data.json"
HTML_PATH = HERE / "kai-panel-v6.html"

BLOCK_RE = re.compile(
    r'(<script id="kai-data" type="application/json">\n?).*?(\n?</script>)',
    re.S,
)


def main() -> None:
    data = json.loads(DATA_PATH.read_text())
    html = HTML_PATH.read_text()
    replacement = json.dumps(data, indent=2)

    new_html, n = BLOCK_RE.subn(lambda m: m.group(1) + replacement + m.group(2), html, count=1)
    if n != 1:
        raise SystemExit("could not find <script id=\"kai-data\"> block in kai-panel-v6.html")

    HTML_PATH.write_text(new_html)
    print(f"injected {DATA_PATH.name} into {HTML_PATH.name}")


if __name__ == "__main__":
    main()
