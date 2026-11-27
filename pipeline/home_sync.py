#!/usr/bin/env python3
"""Rebuild home/clips.json (the home page's clip queue) from exports/*/*.json."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
rows = []
for f in sorted((ROOT / "exports").glob("*/*.json")):
    m = json.loads(f.read_text())
    rows.append({"clip": f.stem, "post_title": m.get("post", {}).get("title", ""), "seconds": m["duration"],
                 "layout": m["layout"], "source": Path(m["source"]).stem, "rendered": m["rendered_at"][:10],
                 "status": m["status"].replace("_", " "), "posted_to": ", ".join(m.get("posted_to", []))})
(ROOT / "home").mkdir(exist_ok=True)
(ROOT / "home/clips.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
print(f"{len(rows)} clips -> home/clips.json")
