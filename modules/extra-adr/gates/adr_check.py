# /// script
# requires-python = ">=3.12"
# ///
"""Architecture decision records are well-formed and history is not rewritten.

Checks the ADR folder (``gates/adr_config.json``: the workspace's ``docs/adr`` or the factory's
``knowledge/adr``; on a run that works on its own branch, the folder in its worktree):

- every ``*.md`` (but README) is named ``NNNN-title.md``, numbers unique and contiguous from 0001;
- the format of the chosen template (nygard or madr): title, date, status, required sections
  (new records need every section, including the alternatives considered and the links);
- the status is one of Proposed, Accepted, Rejected, Deprecated, Superseded; a Superseded record
  says by which; every Supersedes / Superseded by link resolves; an Accepted record that supersedes
  another has marked it Superseded;
- a record that was Accepted (as last checked, or as committed in git) changed only its status and
  links, and was not deleted or reopened.

On a pass the accepted records are remembered (``runs/modules/extra-adr/adr_snapshot.json``), so a
later rewrite is caught even when it was committed. The index in the folder's README (between its
``adr-index`` markers) is refreshed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _adr_lib import check, list_adrs, make_snapshot, update_index  # noqa: E402
from _common import context, factory_root, read_json, remap_to_worktree, verdict  # noqa: E402

ctx = context()
cfg = read_json(Path(__file__).parent / "adr_config.json") or {}
template = str(cfg.get("template") or "nygard")
if str(cfg.get("location") or "project") == "factory":
    folder = factory_root() / str(cfg.get("factory_adr_dir") or "knowledge/adr")
else:
    folder = (factory_root().parent / str(cfg.get("project_adr_dir") or "docs/adr")).resolve()
    if ctx.get("run_dir"):
        folder = Path(remap_to_worktree(str(folder), ctx["run_dir"]))
snap_path = factory_root() / "runs" / "modules" / "extra-adr" / "adr_snapshot.json"
snapshot = read_json(snap_path) or {}

problems, adrs = check(folder, template, snapshot)
detail = {"folder": str(folder), "template": template, "adrs": [{k: a[k] for k in ("number", "title", "status", "file")} for a in adrs]}
if problems:
    verdict(False, f"{len(problems)} problem(s) with the decision records in {folder}: " + "; ".join(problems[:8])
            + (" (and more)" if len(problems) > 8 else "") + ". See rules/adr.md.", detail={**detail, "problems": problems})
snap_path.parent.mkdir(parents=True, exist_ok=True)
snap_path.write_text(json.dumps(make_snapshot(folder), indent=1), encoding="utf-8")
if folder.is_dir() and adrs:
    update_index(folder, create=False)
by = {}
for a in list_adrs(folder):
    by[a["status"] or "?"] = by.get(a["status"] or "?", 0) + 1
verdict(True, f"{len(adrs)} decision record(s) in order" + (": " + ", ".join(f"{n} {s.lower()}" for s, n in sorted(by.items())) if by else " (none yet)"),
        detail=detail, vars={"adr_count": len(adrs), "adr_proposed": by.get("Proposed", 0)})
