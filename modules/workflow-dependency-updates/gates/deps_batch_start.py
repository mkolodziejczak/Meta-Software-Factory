# /// script
# requires-python = ">=3.12"
# ///
"""Dependency updates, per batch, first: settle the batch before, then snapshot this one.

1. A batch that started but never verified (its updater or its checks kept failing) is reverted:
   its manifest and lockfiles are put back from the snapshot taken when it started, the project's
   install is re-run, and it is recorded as skipped with the reason. So a failed batch never leaks
   into the next one.
2. Every manifest and lockfile of this batch's surface is copied to
   ``<run>/deps/batches/<id>/before/`` and recorded in ``state.json`` (the updater restores from
   there when it gives up; deps_verify compares against it).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402
from _deps_lib import save_state, settle_unverified, snapshot, surface_dir  # noqa: E402

ctx = context()
run_dir = Path(ctx["run_dir"])
item = ctx.get("item") or {}
bid = str(ctx.get("item_id") or item.get("id") or "")
if not bid:
    verdict(False, "no batch: this gate runs inside the update loop")
reverted = settle_unverified(run_dir, ctx, exclude=bid)
d = surface_dir(ctx, item)
if d is None:
    verdict(False, f"batch {bid}: its surface folder {item.get('path')!r} does not exist")
files = snapshot(run_dir, bid, [d])
save_state(run_dir, bid, status="started", files=files, surface_path=str(d), tool=item.get("tool"), ecosystem=item.get("ecosystem"))
note = f"; reverted the failed batch {', '.join(r['id'] for r in reverted)} first" if reverted else ""
verdict(True, f"snapshot of {len(files)} manifest/lock file(s) in {d.name or d}{note}",
        detail={"files": [f["path"] for f in files], "reverted": reverted,
                "restore": f"copy back from {run_dir / 'deps' / 'batches' / bid / 'before'} (see state.json: path <- copy)"})
