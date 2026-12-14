# /// script
# requires-python = ">=3.12"
# ///
"""Explore, last step: install the codebase map into the factory's ``knowledge/codebase/``.

Checks that the synthesis wrote REPO_MAP.md, ARCHITECTURE.md and DIRECTORY_MAP.md, then replaces
``knowledge/codebase/`` with the synthesised documents plus every partition README (as
``partitions/<id>.md``) and symbol map, and records ``freshness.json``: the git SHA of each
repository at scan time, so ``explore_freshness.py`` can tell later whether the map is stale.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402
from _explore_lib import factory_root, read_json, utc_now, write_json  # noqa: E402

REQUIRED = ("REPO_MAP.md", "ARCHITECTURE.md", "DIRECTORY_MAP.md")

ctx = context()
run_dir = Path(ctx["run_dir"])
src = run_dir / "explore" / "codebase"
missing = [n for n in REQUIRED if not (src / n).is_file() or (src / n).stat().st_size == 0]
if missing:
    verdict(False, f"synthesis did not write {', '.join(missing)} in {src}")

scan = read_json(run_dir / "explore" / "scan.json") or {}
parts = (read_json(run_dir / "explore" / "partitions.json") or {}).get("items", [])

dest = factory_root() / "knowledge" / "codebase"
staging = dest.with_name("codebase.new")
if staging.exists():
    shutil.rmtree(staging)
shutil.copytree(src, staging)

copied, absent = [], []
for p in parts:
    pdir = run_dir / "explore" / "partitions" / p["id"]
    readme = pdir / "README.md"
    if readme.is_file() and readme.stat().st_size > 0:
        (staging / "partitions").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(readme, staging / "partitions" / f"{p['id']}.md")
        sym = pdir / "symbols.md"
        if sym.is_file():
            shutil.copyfile(sym, staging / "partitions" / f"{p['id']}.symbols.md")
        copied.append(p["id"])
    else:
        absent.append(p["id"])

freshness = {
    "generated_at": utc_now(),
    "run_id": ctx.get("run_id"),
    "mode": scan.get("mode"),
    "depth": scan.get("depth"),
    "scanned_at": scan.get("at"),
    "repos": [
        {"id": r["id"], "path": r["path"], "sha": r.get("head_sha"), "branch": r.get("branch"),
         "dirty_at_scan": r.get("dirty", False), "file_count": r.get("file_count")}
        for r in scan.get("repos", [])
    ],
    "partitions": [
        {"id": p["id"], "repo": p["repo"], "directories": p["directories"], "documented": p["id"] in copied}
        for p in parts
    ],
}
write_json(staging / "freshness.json", freshness)

old = dest.with_name("codebase.old")
if old.exists():
    shutil.rmtree(old)
if dest.exists():
    dest.rename(old)
staging.rename(dest)
if old.exists():
    shutil.rmtree(old, ignore_errors=True)

reason = f"codebase map installed in knowledge/codebase ({len(copied)} partition READMEs)"
if absent:
    reason += f"; no README for: {', '.join(absent)}"
verdict(True, reason, detail={"dest": str(dest), "partitions": copied, "missing_partitions": absent},
        vars={"codebase_stale": False})
