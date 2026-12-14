# /// script
# requires-python = ">=3.12"
# ///
"""Docs to tasks, last step: put the validated split on the factory's board.

New tasks become cards at the end of Backlog. A card with the same id that has not started yet
is updated in place (ticked acceptance criteria that did not change stay ticked); a card that
has started (In progress, Review, Done, or with any run) is never touched. Running the same
split twice changes nothing the second time. The board lives in
``<factory>/knowledge/board/board.json``.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, verdict  # noqa: E402
from _docs_tasks_lib import bases, board_lib, doc_files, factory_root, out_dir, read_json, workflows  # noqa: E402

ctx = context()
path = artifact_path(ctx, "tasks")
if path is None or not path.is_file():
    path = out_dir(ctx) / "tasks.json"
data = read_json(path)
if not isinstance(data, dict):
    verdict(False, f"no valid tasks.json at {path}")

bl = board_lib()
root = factory_root()
inputs = ctx.get("inputs") or {}
granularity = str(inputs.get("granularity") or "normal")
ws = Path(ctx.get("workspace") or ".")


def land(board):
    problems = bl.validate_split(data, doc_files=doc_files(ctx), bases=bases(ctx), workflows=[w["id"] for w in workflows()],
                                 existing_ids=[c["id"] for c in board["cards"]], granularity=granularity)
    if problems:
        return None, problems
    source = {"kind": "import", "run_id": ctx.get("run_id"), "docs_path": inputs.get("docs_path")}
    report = bl.merge_split(board, data, source=source, bases=bases(ctx), workspace=ws)
    entry = next((i for i in board["imports"] if i.get("run_id") == ctx.get("run_id")), None)
    if entry is None:
        # Run without the board (`factory run docs_to_tasks`): this is its last step, so it is done.
        entry = {"run_id": ctx.get("run_id"), "docs_path": inputs.get("docs_path"), "granularity": granularity,
                 "started_at": bl.utc_now(), "status": "completed", "finished_at": bl.utc_now()}
        board["imports"].append(entry)
    entry["report"] = {k: len(v) for k, v in report.items()}
    entry["installed_at"] = bl.utc_now()
    board["imports"] = board["imports"][-20:]
    return report, []


report, problems = bl.update(root, land)
if problems:
    verdict(False, f"the split no longer validates against the board: {'; '.join(problems[:5])}", detail={"problems": problems})
summary = (f"{len(report['added'])} new card(s) in Backlog, {len(report['updated'])} updated, "
           f"{len(report['unchanged'])} unchanged, {len(report['kept_started'])} already started and left as they are")
(out_dir(ctx) / "install_report.md").write_text(
    "# On the board\n\n" + summary + ".\n\n"
    + "".join(f"- {k.replace('_', ' ')}: {', '.join(v) if v else 'none'}\n" for k, v in report.items()),
    encoding="utf-8")
verdict(True, summary, detail=report)
