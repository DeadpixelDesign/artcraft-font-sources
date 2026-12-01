#!/usr/bin/env python3
"""Prepare only public catalog assets for the GitHub Pages artifact."""
import json
import shutil
from pathlib import Path

root = Path(__file__).resolve().parent
site = root / "_site"
if site.exists():
    shutil.rmtree(site)
site.mkdir(parents=True)
shutil.copy2(root / "sources.json", site / "sources.json")
shutil.copy2(root / "README.md", site / "README.md")
shutil.copy2(root / ".nojekyll", site / ".nojekyll")
shutil.copytree(root / "indexes", site / "indexes")

catalog = json.loads((root / "sources.json").read_text(encoding="utf-8"))
items = "\n".join(
    f'<li><a href="{entry["path"]}">{entry["name"]}</a> — {entry["families"]} families / {entry["files"]} files</li>'
    for entry in catalog["indexes"]
)
(site / "index.html").write_text(
    "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>ArtCraft Font Sources</title>"
    "<main><h1>ArtCraft Font Sources</h1><p>ArtCraft schema 1.2 indexes. Add an individual JSON index to ArtCraft Launcher, or use the combined <a href=\"sources.json\">sources.json catalog</a>.</p><ul>"
    + items
    + "</ul><p>Font files stay hosted by their upstream foundries. Each file and license is pinned by SHA-256.</p></main></html>\n",
    encoding="utf-8",
)
