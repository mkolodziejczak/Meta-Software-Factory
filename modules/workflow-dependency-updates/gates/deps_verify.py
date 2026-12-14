# /// script
# requires-python = ">=3.12"
# ///
"""Dependency updates, per batch, last: did the manifest and lockfile really change as planned?

Reads the updater's ``<run>/deps/batches/<id>/result.json``:

    {"status": "updated" | "skipped", "reason": "...",
     "packages": [{"name": "...", "to": "1.2.3", "held_back": "why (optional)"}],
     "breaking_changes": ["..."], "notes": "..."}

- **updated**: some manifest or lockfile of the surface differs from the snapshot taken when the
  batch started, and every planned package now resolves (in the lockfile, else the manifest) to its
  planned version or newer, unless the result holds it back with a reason.
- **skipped**: the reason is given and every manifest and lockfile is back exactly as the snapshot.

On a pass the batch is recorded as updated (or skipped); on a failure the loop gives up on the batch
and the next batch's start (or the settle step) reverts it.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, read_json, verdict  # noqa: E402
from _deps_lib import batch_dir, batch_state, changed_files, compare, resolved_version, save_state, surface_dir  # noqa: E402

ctx = context()
run_dir = Path(ctx["run_dir"])
item = ctx.get("item") or {}
bid = str(ctx.get("item_id") or item.get("id") or "")
st = batch_state(run_dir, bid)
if not st.get("files") and st.get("status") != "started":
    verdict(False, f"batch {bid} has no snapshot; the batch start step did not run")
d = surface_dir(ctx, item) or Path(st.get("surface_path") or ".")
result = read_json(batch_dir(run_dir, bid) / "result.json")
if not isinstance(result, dict):
    verdict(False, f"the updater wrote no result for batch {bid} (deps/batches/{bid}/result.json): say what was updated, or that it was skipped and why")
status = str(result.get("status") or "").lower()
changed = changed_files(st.get("files") or [])
rel = [Path(c).name for c in changed]

if status == "skipped":
    reason = str(result.get("reason") or "").strip()
    if not reason:
        verdict(False, f"batch {bid} is marked skipped without a reason; write why in result.json")
    if changed:
        verdict(False, f"batch {bid} is marked skipped but {', '.join(rel)} still differ from the snapshot taken at the start; "
                f"copy them back from deps/batches/{bid}/before/ (state.json maps each copy to its path) and reinstall")
    save_state(run_dir, bid, status="skipped", reason=reason, result=result)
    verdict(True, f"batch {bid} skipped and fully reverted: {reason[:200]}", vars={"deps_last_batch": "skipped"})

if status != "updated":
    verdict(False, f"result.json status must be 'updated' or 'skipped', not {status!r}")
if not changed:
    verdict(False, f"batch {bid}: no manifest or lockfile changed since the batch started; nothing was updated")

said = {str(p.get("name")): p for p in result.get("packages") or [] if isinstance(p, dict)}
eco = str(item.get("ecosystem") or st.get("ecosystem") or "")
problems: list[str] = []
done: list[dict[str, object]] = []
held: list[dict[str, object]] = []
for e in item.get("packages") or []:
    name, target = str(e.get("name")), str(e.get("target") or "")
    r = said.get(name) or {}
    if str(r.get("held_back") or "").strip():
        held.append({"name": name, "current": e.get("current"), "target": target, "reason": str(r["held_back"]).strip()})
        continue
    now_v = resolved_version(eco, d, name)
    if now_v is None:
        # Not readable from this ecosystem's files: the planned version must at least appear in a changed file.
        if any(target and target in Path(c).read_text(encoding="utf-8", errors="replace") for c in changed if Path(c).is_file()):
            done.append({"name": name, "from": e.get("current"), "to": target, "checked": "text"})
        else:
            problems.append(f"{name}: planned {target}, but no changed manifest or lockfile mentions it")
        continue
    if target and compare(now_v, target) < 0:
        problems.append(f"{name}: planned {target}, the project now resolves {now_v}")
    else:
        done.append({"name": name, "from": e.get("current"), "to": now_v, "checked": "lockfile"})

if problems:
    verdict(False, f"batch {bid} did not change as planned: " + "; ".join(problems[:10])
            + ". Update them, or hold one back in result.json with a reason (held_back).",
            detail={"problems": problems, "changed": changed, "updated": done, "held_back": held})
save_state(run_dir, bid, status="updated", updated=done, held_back=held, changed=changed, result=result)
verdict(True, f"batch {bid}: {len(done)} package(s) at their planned version" + (f", {len(held)} held back with a reason" if held else "")
        + f"; changed {', '.join(sorted(set(rel)))}", detail={"updated": done, "held_back": held, "changed": changed},
        vars={"deps_last_batch": "updated"})
