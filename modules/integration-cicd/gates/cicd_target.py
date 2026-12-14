# /// script
# requires-python = ">=3.12"
# ///
"""CI fix target: which branch to fix, in which folder, on which CI platform.

Input ``target`` (the run's inputs):

- the id of a work run that ran on its own branch (``runs/<id>/branches.json``): its branch(es),
  fixed in that run's worktree;
- a branch name: fixed where that branch is checked out (the person's checkout or a work run's
  worktree), else in a new worktree under ``<factory>/worktrees/cifix-<run id>/``;
- empty: the branch checked out in each workspace repository, fixed in place.

When this run itself works on its own branch, its worktree is switched to the target branch
instead, so the fix and every command run in one place.

Writes ``ci/target.json`` ({target, kind, repos: [{id, repo, path, branch, provider, ...}]})
and, when the fix happens outside the original checkout, ``ci/build_status.json``: the project's
build/test commands pointed at that folder, so the regression floor runs there.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import PLATFORM, detect, factory_root, git, runs_dir, workspace_repos  # noqa: E402
from _common import context, knowledge_path, read_json, verdict  # noqa: E402

RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,80}$")


def worktrees(repo: Path) -> dict[str, Path]:
    """branch -> folder where it is checked out (the main checkout included)."""
    out: dict[str, Path] = {}
    text = git(["worktree", "list", "--porcelain"], repo) or ""
    path: Path | None = None
    for line in text.splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree "):].strip())
        elif line.startswith("branch refs/heads/") and path is not None:
            out[line[len("branch refs/heads/"):].strip()] = path
    return out


def has_branch(repo: Path, branch: str) -> str | None:
    """'local' | 'remote' | None (fetches the branch from origin when only the remote may have it)."""
    if git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], repo) is not None:
        return "local"
    if git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"], repo) is None:
        git(["fetch", "--quiet", "origin", f"+{branch}:refs/remotes/origin/{branch}"], repo, timeout=180)
    if git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"], repo) is not None:
        return "remote"
    return None


def wanted(ctx: dict[str, Any], target: str) -> tuple[str, list[dict[str, Any]], list[str]]:
    """(kind, [{id, repo, branch}], problems)."""
    problems: list[str] = []
    if target and RUN_ID.match(target) and (runs_dir() / target / "branches.json").is_file():
        data = read_json(runs_dir() / target / "branches.json") or {}
        rows = [{"id": Path(r["repo"]).name, "repo": Path(r["repo"]), "branch": r["branch"], "worktree": r.get("worktree")}
                for r in data.get("repos") or [] if r.get("repo") and r.get("branch")]
        if not rows:
            problems.append(f"work {target} has no branch recorded")
        return "work", rows, problems
    own = read_json(Path(ctx["run_dir"]) / "branches.json") if ctx.get("run_dir") else None
    repos = workspace_repos(own["original"] if own else ctx.get("workspace"))
    if not repos:
        return "none", [], ["no git repository found in the workspace"]
    rows = []
    if target:
        branch = target.removeprefix("origin/").removeprefix("refs/heads/")
        for w in repos:
            if has_branch(w["path"], branch):
                rows.append({"id": w["id"], "repo": w["path"], "branch": branch})
        if not rows:
            problems.append(f"no workspace repository has a branch {branch!r}, locally or on origin")
        return "branch", rows, problems
    for w in repos:
        b = git(["rev-parse", "--abbrev-ref", "HEAD"], w["path"])
        if not b or b == "HEAD":
            problems.append(f"{w['id']}: not on a branch (detached HEAD); name the branch to fix")
            continue
        rows.append({"id": w["id"], "repo": w["path"], "branch": b})
    return "current", rows, problems


def place(ctx: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Decide the folder each branch is fixed in."""
    problems: list[str] = []
    own = read_json(Path(ctx["run_dir"]) / "branches.json") if ctx.get("run_dir") else None
    own_wt = {str(Path(r["repo"]).resolve()).lower(): Path(r["worktree"]) for r in (own or {}).get("repos") or []}
    out = []
    for r in rows:
        repo: Path = Path(r["repo"]).resolve()
        branch = r["branch"]
        row = {"id": r["id"], "repo": str(repo), "branch": branch, "created_worktree": False, "switched_own_worktree": False}
        mine = own_wt.get(str(repo).lower())
        if mine is not None:
            # This run has its own worktree for the repository: put the target branch there.
            current = git(["rev-parse", "--abbrev-ref", "HEAD"], mine)
            if current != branch:
                kind = None if has_branch(repo, branch) == "local" else "remote"
                args = ["switch", branch] if kind is None else ["switch", "-c", branch, "--track", f"origin/{branch}"]
                if git(args, mine) is None:
                    elsewhere = worktrees(repo).get(branch)
                    problems.append(f"{r['id']}: could not switch this run's worktree to {branch}"
                                    + (f" (it is checked out in {elsewhere})" if elsewhere else "")
                                    + "; start the CI fix without its own branch to fix it where it is checked out")
                    continue
                row["switched_own_worktree"] = True
            row["path"] = str(mine)
        else:
            where = worktrees(repo).get(branch)
            if where is not None and where.exists():
                row["path"] = str(where)
            else:
                dest = factory_root() / "worktrees" / f"cifix-{ctx.get('run_id', 'manual')}" / repo.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                kind = has_branch(repo, branch)
                args = ["worktree", "add", "-q", str(dest), branch] if kind == "local" else \
                    ["worktree", "add", "-q", "--track", "-b", branch, str(dest), f"origin/{branch}"]
                if git(args, repo, timeout=300) is None:
                    problems.append(f"{r['id']}: could not check out {branch} in a worktree at {dest}")
                    continue
                # CI judged what origin has: start from there when this clone's branch is behind it.
                git(["fetch", "--quiet", "origin", f"+{branch}:refs/remotes/origin/{branch}"], repo, timeout=180)
                if git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"], dest) is not None:
                    git(["merge", "--quiet", "--ff-only", f"origin/{branch}"], dest)
                row["path"] = str(dest)
                row["created_worktree"] = True
        provider, why = detect(row["path"])
        row.update(provider=provider, provider_why=why, platform=PLATFORM.get(provider or "", None))
        out.append(row)
    return out, problems


def remapped_build_status(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """knowledge/build_status.json with each cwd moved from the original checkout to the fix folder."""
    data = read_json(knowledge_path("build_status.json"))
    if not isinstance(data, dict) or not isinstance(data.get("repos"), list):
        return None
    base = factory_root().parent
    moves = [(Path(r["repo"]).resolve(), Path(r["path"]).resolve()) for r in rows if Path(r["repo"]).resolve() != Path(r["path"]).resolve()]
    if not moves:
        return None
    out = []
    for e in data["repos"]:
        e = dict(e)
        cwd = e.get("cwd")
        p = Path(cwd) if cwd and Path(cwd).is_absolute() else (base / (cwd or "")).resolve()
        for orig, new in moves:
            try:
                rel = p.resolve().relative_to(orig)
            except ValueError:
                continue
            e["cwd"] = str(new / rel)
            break
        else:
            e["cwd"] = str(p)
        out.append(e)
    return {**data, "repos": out}


def main() -> None:
    ctx = context()
    target = str((ctx.get("inputs") or {}).get("target") or "").strip()
    kind, rows, problems = wanted(ctx, target)
    if problems and not rows:
        verdict(False, "; ".join(problems))
    placed, more = place(ctx, rows)
    problems += more
    if not placed:
        verdict(False, "; ".join(problems) or "nothing to fix")
    no_ci = [r for r in placed if not r["provider"]]
    placed = [r for r in placed if r["provider"]]
    if not placed:
        verdict(False, "no CI platform found: " + "; ".join(f"{r['id']}: {r['provider_why']}" for r in no_ci)
                + ". CI fix works with GitHub Actions and GitLab CI.")
    run_dir = Path(ctx["run_dir"])
    (run_dir / "ci").mkdir(parents=True, exist_ok=True)
    doc = {"target": target, "kind": kind, "repos": placed, "skipped": [{"id": r["id"], "why": r["provider_why"]} for r in no_ci],
           "problems": problems}
    tpath = run_dir / "ci" / "target.json"
    tpath.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    arts = {"ci_target": str(tpath)}
    bs = remapped_build_status(placed) if not (run_dir / "branches.json").is_file() else None
    if bs is not None:
        bpath = run_dir / "ci" / "build_status.json"
        bpath.write_text(json.dumps(bs, indent=1), encoding="utf-8")
        arts["build_status"] = str(bpath)
    first = placed[0]
    where = "; ".join(f"{r['id']}: {r['branch']} on {r['platform']} in {r['path']}" for r in placed)
    verdict(True, f"fixing {where}" + (f" (also: {'; '.join(problems)})" if problems else ""),
            detail=doc, artifacts=arts,
            vars={"ci_branch": first["branch"], "ci_path": first["path"], "ci_provider": first["provider"], "ci_green": False, "ci_stopped": False})


if __name__ == "__main__":
    main()
