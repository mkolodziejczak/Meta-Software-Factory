# /// script
# requires-python = ">=3.12"
# ///
"""Explore, step 1: inventory every repository in scope without reading source.

Per repository: HEAD sha and branch (the state the map will describe), file and directory
counts, extensions, top-level directories with file counts, manifests found and the stacks they
imply, and an estimated token size. Writes ``explore/scan.json`` and a readable
``explore/scan.md`` into the run folder.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402
from _explore_lib import (  # noqa: E402
    STACK_MARKERS, TOKENS_PER_FILE, branch, factory_root, head_sha, is_dirty, list_files,
    rel_or_abs, repo_ids, repos_in_scope, utc_now, write_json,
)

ctx = context()
inputs = ctx.get("inputs") or {}
depth = str(inputs.get("depth") or "standard")
if depth not in TOKENS_PER_FILE:
    depth = "standard"
run_dir = Path(ctx["run_dir"])
repos = repos_in_scope(ctx)
ids = repo_ids(repos)

out_repos = []
for repo in repos:
    files = list_files(repo, ignore=factory_root())
    exts = Counter((Path(f).suffix.lower() or Path(f).name) for f in files)
    top = Counter(f.split("/")[0] if "/" in f else "." for f in files)
    dirs = {f.rsplit("/", 1)[0] for f in files if "/" in f}
    names = {Path(f).name for f in files}
    configs = sorted({f for f in files if Path(f).name in STACK_MARKERS and f.count("/") <= 2})
    stacks = sorted({STACK_MARKERS[Path(f).name] for f in configs})
    manifests_per_dir = Counter(f.rsplit("/", 1)[0] if "/" in f else "." for f in configs
                                if Path(f).name in ("package.json", "go.mod", "pyproject.toml", "Cargo.toml", "pubspec.yaml"))
    out_repos.append({
        "id": ids[repo],
        "path": rel_or_abs(repo),
        "abs_path": str(repo),
        "git": (repo / ".git").exists(),
        "head_sha": head_sha(repo),
        "branch": branch(repo),
        "dirty": is_dirty(repo),
        "file_count": len(files),
        "dir_count": len(dirs),
        "extensions": dict(exts.most_common(15)),
        "top_level_dirs": [{"name": n, "file_count": c} for n, c in top.most_common()],
        "config_files": configs[:60],
        "stacks": stacks,
        "monorepo": len(manifests_per_dir) > 1 or "pnpm-workspace.yaml" in names,
        "estimated_tokens": len(files) * TOKENS_PER_FILE[depth],
    })

if not any(r["file_count"] for r in out_repos):
    verdict(False, f"nothing to explore: no source files found in {', '.join(str(r) for r in repos)}")

scan = {
    "at": utc_now(),
    "run_id": ctx.get("run_id"),
    "mode": inputs.get("mode") or "general",
    "depth": depth,
    "repos": out_repos,
    "total_files": sum(r["file_count"] for r in out_repos),
    "estimated_total_tokens": sum(r["estimated_tokens"] for r in out_repos),
}
write_json(run_dir / "explore" / "scan.json", scan)

lines = [f"# Inventory ({scan['total_files']} files, {len(out_repos)} repositories, depth {depth})", ""]
for r in out_repos:
    lines += [
        f"## {r['id']} (`{r['path']}`)",
        f"- HEAD {r['head_sha'] or 'n/a'} on {r['branch'] or 'n/a'}" + (" (uncommitted changes)" if r["dirty"] else ""),
        f"- {r['file_count']} files in {r['dir_count']} directories; stacks: {', '.join(r['stacks']) or 'unknown'}"
        + ("; monorepo" if r["monorepo"] else ""),
        "- extensions: " + ", ".join(f"{k} {v}" for k, v in r["extensions"].items()),
        "- top-level: " + ", ".join(f"{d['name']} ({d['file_count']})" for d in r["top_level_dirs"][:25]),
        "",
    ]
(run_dir / "explore" / "scan.md").write_text("\n".join(lines), encoding="utf-8")

verdict(
    True,
    f"{scan['total_files']} files in {len(out_repos)} repositories",
    detail={"repos": [{k: r[k] for k in ("id", "path", "head_sha", "file_count", "stacks")} for r in out_repos]},
    artifacts={"scan": str(run_dir / "explore" / "scan.json"), "scan_md": str(run_dir / "explore" / "scan.md")},
    vars={"explore_repo_count": len(out_repos), "explore_file_count": scan["total_files"]},
)
