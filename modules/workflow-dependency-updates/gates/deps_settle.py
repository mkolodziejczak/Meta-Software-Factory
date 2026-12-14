# /// script
# requires-python = ">=3.12"
# ///
"""Dependency updates, after the loop: revert what failed, and write the outcome of every batch.

The last batch may have failed after its retries; it is reverted like any other failed batch (its
manifest and lockfiles restored from the snapshot, the install re-run). Then ``<run>/deps/results.json``
lists every planned batch with its outcome (updated, skipped, reverted, not run) and every package
that was not planned, with the reason. Sets ``vars.deps_updated`` (batches that went in).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, read_json, verdict  # noqa: E402
from _deps_lib import batch_state, now, settle_unverified, write_json  # noqa: E402

ctx = context()
run_dir = Path(ctx["run_dir"])
reverted = settle_unverified(run_dir, ctx)
plan = read_json(artifact_path(ctx, "batches") or run_dir / "batches.json") or {}
batches = []
for b in plan.get("items") or []:
    st = batch_state(run_dir, b["id"])
    status = st.get("status") or "not_run"
    batches.append({"id": b["id"], "title": b["title"], "kind": b["kind"], "ecosystem": b["ecosystem"], "surface": b["surface"],
                    "status": status, "reason": st.get("reason"), "updated": st.get("updated") or [], "held_back": st.get("held_back") or [],
                    "planned": b["packages"], "breaking_changes": (st.get("result") or {}).get("breaking_changes") or [],
                    "reinstall": st.get("reinstall") or []})
n = {k: sum(1 for b in batches if b["status"] == k) for k in ("updated", "skipped", "reverted", "not_run")}
out = run_dir / "deps" / "results.json"
write_json(out, {"generated_at": now(), "batches": batches, "not_planned": plan.get("skipped") or [], "counts": n})
summary = f"{n['updated']} batch(es) updated, {n['skipped']} skipped, {n['reverted']} reverted" + (f", {n['not_run']} not run" if n["not_run"] else "")
verdict(True, summary, detail={"reverted": reverted, "counts": n}, artifacts={"results": str(out)},
        vars={"deps_updated": n["updated"], "deps_reverted": n["reverted"] + n["skipped"]})
