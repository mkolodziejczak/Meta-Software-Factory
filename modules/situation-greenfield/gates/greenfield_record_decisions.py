# /// script
# requires-python = ">=3.12"
# ///
"""Greenfield: install the scaffold's decision record as knowledge/decisions.md.

The scaffold agent starts from the seeded knowledge/decisions.md and writes the complete record
as its `decisions_md` artifact; this gate checks it is substantive and copies it into the
factory's knowledge, where every later agent reads it.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, knowledge_path, verdict  # noqa: E402

MIN_CHARS = 200

ctx = context()
src = artifact_path(ctx, "decisions_md")
if src is None or not src.is_file():
    verdict(False, "the scaffold wrote no decisions record (artifact decisions_md): write down every stack and architecture decision")
text = src.read_text(encoding="utf-8", errors="replace")
if len(text.strip()) < MIN_CHARS:
    verdict(False, f"the decisions record has {len(text.strip())} characters: record each decision with its reason")
dst = knowledge_path("decisions.md")
dst.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(src, dst)
verdict(True, "decisions recorded in knowledge/decisions.md", detail={"path": str(dst)})
