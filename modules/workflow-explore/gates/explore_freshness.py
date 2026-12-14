# /// script
# requires-python = ">=3.12"
# ///
"""Is the factory's codebase map (``knowledge/codebase/``) stale? Advisory: always passes.

Compares the git SHA each repository had when Explore mapped it (``freshness.json``) with its
current HEAD; for a repository that moved, lists the changed files and the partitions whose
directories they fall in. Sets ``vars.codebase_stale`` (true/false), ``vars.codebase_map_present``
and ``vars.codebase_stale_partitions`` so a pipeline can branch on them (``when:
"vars.codebase_stale"``), and works as a ``check:`` on any process step.

By hand, from the factory folder: ``python gates/explore_freshness.py`` (no engine context
needed). Uncommitted edits do not make the map stale; commits do.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _explore_lib import factory_root, git, head_sha, read_json, resolve_recorded  # noqa: E402


def emit(passed: bool, reason: str, detail: dict, vars: dict) -> None:  # noqa: A002
    print(json.dumps({"passed": passed, "reason": reason, "detail": detail, "artifacts": {}, "vars": vars}, default=str), flush=True)
    sys.exit(0)


def in_partition(path: str, directories: list[str]) -> bool:
    for d in directories:
        if d == ".":
            if "/" not in path:
                return True
        elif d.endswith("/*"):
            base = d[:-2]
            if path.startswith(base + "/") and "/" not in path[len(base) + 1:]:
                return True
        elif path == d or path.startswith(d + "/"):
            return True
    return False


raw = os.environ.get("SWARM_GATE_CONTEXT")
ctx = json.loads(raw) if raw else {}
codebase = factory_root() / "knowledge" / "codebase"
meta = read_json(codebase / "freshness.json")

if not isinstance(meta, dict) or not meta.get("repos"):
    emit(True, "no codebase map yet (knowledge/codebase/freshness.json is missing): run the Explore pipeline",
         {"map": str(codebase)}, {"codebase_stale": True, "codebase_map_present": False, "codebase_stale_partitions": []})

parts = meta.get("partitions") or []
repos_out = []
stale_parts: set[str] = set()
unmapped: list[str] = []
for r in meta["repos"]:
    path = resolve_recorded(r.get("path") or "")
    entry = {"id": r.get("id"), "path": str(path), "mapped_sha": r.get("sha")}
    if not path.is_dir():
        entry.update(state="missing", note="repository folder not found")
    elif not r.get("sha"):
        entry.update(state="unknown", note="not a git repository when mapped; cannot compare")
    else:
        now = head_sha(path)
        entry["head_sha"] = now
        if now is None:
            entry.update(state="unknown", note="no git HEAD now")
        elif now == r["sha"]:
            entry.update(state="fresh")
        else:
            rc_count, behind = git(path, "rev-list", "--count", f"{r['sha']}..HEAD")
            rc_diff, diff = git(path, "diff", "--name-only", r["sha"], "HEAD")
            if rc_count != 0 or rc_diff != 0:
                entry.update(state="stale", note="mapped commit is no longer in this history (rebased or another branch)")
                stale_parts |= {p["id"] for p in parts if p.get("repo") == r.get("id")}
            else:
                changed = [f for f in diff.splitlines() if f]
                mine = [p for p in parts if p.get("repo") == r.get("id")]
                hit = {p["id"] for p in mine for f in changed if in_partition(f, p.get("directories") or [])}
                covered = {f for f in changed if any(in_partition(f, p.get("directories") or []) for p in mine)}
                unmapped += [f"{r.get('id')}:{f}" for f in changed if f not in covered][:50]
                stale_parts |= hit
                entry.update(state="stale" if changed else "moved", commits_behind=int(behind or 0),
                             files_changed=len(changed), changed_sample=changed[:30], stale_partitions=sorted(hit))
    repos_out.append(entry)

# Repositories the run works on that the map does not cover at all.
mapped_paths = {Path(e["path"]).resolve() for e in repos_out}
unmapped_repos = [r for r in (ctx.get("repos") or []) if Path(r).resolve() not in mapped_paths]

stale = any(e["state"] in ("stale", "missing") for e in repos_out) or bool(unmapped_repos)
summary = ", ".join(
    f"{e['id']}: {e['state']}" + (f" ({e.get('commits_behind', '?')} commits, {e.get('files_changed', '?')} files)" if e["state"] == "stale" else "")
    for e in repos_out
)
if unmapped_repos:
    summary += f"; not mapped: {', '.join(unmapped_repos)}"
reason = ("codebase map is STALE: " if stale else "codebase map is fresh: ") + summary
if stale:
    reason += ". Re-run Explore, or read the stale partitions' source directly."
emit(
    True,
    reason,
    {"generated_at": meta.get("generated_at"), "repos": repos_out, "stale_partitions": sorted(stale_parts),
     "unmapped_changes": unmapped, "unmapped_repos": unmapped_repos},
    {"codebase_stale": stale, "codebase_map_present": True, "codebase_stale_partitions": sorted(stale_parts)},
)
