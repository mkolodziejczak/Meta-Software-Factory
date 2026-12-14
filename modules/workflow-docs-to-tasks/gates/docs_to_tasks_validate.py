# /// script
# requires-python = ">=3.12"
# ///
"""Docs to tasks: is the split (``docs_to_tasks/tasks.json``) well formed?

Deterministic, never a judgement of the content: unique ids; dependencies that exist (in the
split or on the board) and form no cycle; every task with a title, a description long enough
to act on, at least one acceptance criterion, an S/M/L estimate and at least one doc reference
whose file exists; a suggested workflow that this factory has; every document covered by a task
or listed in ``not_actionable`` with a reason. A failure goes back to the agent that wrote it,
with every problem listed.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, verdict  # noqa: E402
from _docs_tasks_lib import bases, board_lib, doc_files, factory_root, out_dir, read_json, workflows, write_json  # noqa: E402

ctx = context()
path = artifact_path(ctx, "tasks")
if path is None or not path.is_file():
    path = out_dir(ctx) / "tasks.json"
if not path.is_file():
    verdict(False, f"tasks.json was not written (expected {path})")
data = read_json(path)
if data is None:
    verdict(False, f"{path.name} is not valid JSON")

bl = board_lib()
board = bl.load(factory_root())
granularity = str((ctx.get("inputs") or {}).get("granularity") or "normal")
problems = bl.validate_split(
    data, doc_files=doc_files(ctx), bases=bases(ctx), workflows=[w["id"] for w in workflows()],
    existing_ids=[c["id"] for c in board["cards"]], granularity=granularity,
)
report = out_dir(ctx) / "validation.json"
write_json(report, {"round": ctx.get("phase_id"), "passed": not problems, "problems": problems})
if problems:
    head = "; ".join(problems[:6])
    more = f" (and {len(problems) - 6} more, all in validation.json)" if len(problems) > 6 else ""
    verdict(False, f"{len(problems)} problem(s) in tasks.json: {head}{more}", detail={"problems": problems, "file": str(path)})
tasks = data["tasks"]
verdict(True, f"{len(tasks)} task(s) in {len(data.get('epics') or [])} epic(s); every document covered",
        detail={"tasks": len(tasks), "epics": len(data.get("epics") or []), "open_questions": len(data.get("open_questions") or [])})
