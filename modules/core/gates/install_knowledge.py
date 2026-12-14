# /// script
# requires-python = ">=3.12"
# ///
"""Configure's last step: move what the run learned into the factory's knowledge/ folder,
where every later run and every agent finds it."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, knowledge_path, read_json, verdict  # noqa: E402

ctx = context()
moved = {}
for art, name in (("project_md", "project.md"), ("build_status", "build_status.json"), ("conventions_md", "conventions.md"), ("baseline", "baseline.json")):
    src = artifact_path(ctx, art)
    if src and src.is_file():
        dst = knowledge_path(name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        moved[art] = str(dst)
if "build_status" not in moved:
    verdict(False, "Configure produced no build_status.json: nothing to install")
status = read_json(knowledge_path("build_status.json")) or {}
knowledge_path("configured.json").write_text(json.dumps({
    "run_id": ctx["run_id"], "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "surfaces": [r.get("repo") for r in status.get("repos", [])],
}, indent=2), encoding="utf-8")
verdict(True, f"knowledge installed: {', '.join(sorted(moved))}", detail=moved)
