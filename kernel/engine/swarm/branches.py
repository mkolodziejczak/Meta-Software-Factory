"""Branch per work: a run works on its own git branch in its own worktree.

When a factory has the ``branches`` feature (module ``feature-branch-per-work``), every run
starts from the current commit of each repository in its workspace on a new branch
``factory/<run-id>-<slug>``, checked out in a worktree under ``<factory>/worktrees/<run-id>``.
The person's own checkout is never touched. At the end of the run whatever is uncommitted is
committed on that branch, and the run page offers: merge it, open a pull request, or discard it.

The run folder keeps ``branches.json``: for each repository its original path, worktree,
branch, base commit and base branch. Gates read it to run the project's commands in the
worktrees instead of the original checkout.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FILE = "branches.json"


class BranchError(Exception):
    pass


def _git(repo: Path, *args: str, check: bool = True, timeout: int = 120) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, check=False)
    if check and proc.returncode != 0:
        raise BranchError(f"git {' '.join(args)} in {repo}: {(proc.stderr or proc.stdout).strip()}")
    return proc


def slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:n].rstrip("-")) or "work"


def worktrees_root() -> Path:
    from swarm import factory  # noqa: PLC0415

    return factory.root() / "worktrees"


@dataclass
class Plan:
    workspace: Path  # what the run works in
    original: Path
    repos: list[dict[str, Any]] = field(default_factory=list)


def prepare(workspace: str | Path, run_id: str, title: str = "") -> Plan | None:
    """Create a branch + worktree per repository. None when the workspace holds no repository
    with commits (nothing to branch: the run works in place)."""
    from swarm import changes  # noqa: PLC0415

    original = Path(workspace).resolve()
    repos = [r for r in changes.find_repos(original) if _git(r, "rev-parse", "HEAD", check=False).returncode == 0]
    if not repos:
        return None
    root = worktrees_root() / run_id
    if root.exists():
        raise BranchError(f"worktree folder already exists: {root}")
    branch = f"factory/{run_id.lower()}-{slug(title)}"
    single = len(repos) == 1 and repos[0] == original
    out: list[dict[str, Any]] = []
    try:
        for repo in repos:
            target = root if single else root / repo.relative_to(original)
            base = _git(repo, "rev-parse", "HEAD").stdout.strip()
            base_branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
            dirty = bool(_git(repo, "status", "--porcelain").stdout.strip())
            target.parent.mkdir(parents=True, exist_ok=True)
            _git(repo, "worktree", "add", "-q", "-b", branch, str(target), base)
            out.append({"repo": str(repo), "worktree": str(target.resolve()), "branch": branch, "base": base,
                        "base_branch": base_branch, "original_was_dirty": dirty})
    except Exception:
        for r in out:
            _git(Path(r["repo"]), "worktree", "remove", "--force", r["worktree"], check=False)
            _git(Path(r["repo"]), "branch", "-D", r["branch"], check=False)
        shutil.rmtree(root, ignore_errors=True)
        raise
    return Plan(workspace=root.resolve(), original=original, repos=out)


def save(run_dir: str | Path, plan: Plan) -> None:
    (Path(run_dir) / FILE).write_text(json.dumps({"workspace": str(plan.workspace), "original": str(plan.original), "repos": plan.repos}, indent=1), encoding="utf-8")


def load(run_dir: str | Path) -> dict[str, Any] | None:
    f = Path(run_dir) / FILE
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        return None


def remap(path: str, run_dir: str | Path) -> str:
    """A path in an original checkout -> the same path in this run's worktree (unchanged otherwise)."""
    data = load(run_dir)
    if not data or not path:
        return path
    p = Path(path)
    for r in data["repos"]:
        orig = Path(r["repo"])
        try:
            rel = p.resolve().relative_to(orig)
        except ValueError:
            continue
        return str(Path(r["worktree"]) / rel)
    return path


def commit_all(run_dir: str | Path, message: str) -> list[dict[str, Any]]:
    """Commit what the run left uncommitted on its branches (never in the original checkout)."""
    data = load(run_dir)
    done = []
    if not data:
        return done
    from swarm import privacy  # noqa: PLC0415

    for r in data["repos"]:
        wt = Path(r["worktree"])
        if not wt.exists():
            continue
        status = [ln for ln in _git(wt, "status", "--porcelain", "--untracked-files=all", check=False).stdout.splitlines() if ln.strip()]
        paths = [ln[3:].strip().strip('"') for ln in status]
        keep = [p for p in paths if not privacy._is_factory_path(p)]  # noqa: SLF001
        if not keep:
            continue
        _git(wt, "add", "--", *keep, check=False)
        res = _git(wt, "-c", "user.name=Software Factory", "-c", "user.email=factory@localhost", "commit", "-q", "-m", message, check=False)
        if res.returncode == 0:
            done.append({"repo": r["repo"], "files": len(keep), "sha": _git(wt, "rev-parse", "HEAD").stdout.strip()})
    return done


def status(run_dir: str | Path) -> dict[str, Any] | None:
    data = load(run_dir)
    if not data:
        return None
    repos = []
    for r in data["repos"]:
        repo, wt = Path(r["repo"]), Path(r["worktree"])
        exists = wt.exists()
        branch_exists = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{r['branch']}", check=False).returncode == 0
        ahead = 0
        files: list[str] = []
        merged = False
        if branch_exists:
            ahead = int((_git(repo, "rev-list", "--count", f"{r['base']}..{r['branch']}", check=False).stdout or "0").strip() or 0)
            files = [f for f in _git(repo, "diff", "--name-only", f"{r['base']}...{r['branch']}", check=False).stdout.splitlines() if f]
            current = _git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False).stdout.strip()
            merged = ahead > 0 and _git(repo, "merge-base", "--is-ancestor", r["branch"], current, check=False).returncode == 0
        uncommitted = bool(exists and _git(wt, "status", "--porcelain", check=False).stdout.strip())
        remote = _git(repo, "remote", check=False).stdout.split()
        repos.append({**r, "worktree_exists": exists, "branch_exists": branch_exists, "commits": ahead, "files": files,
                      "merged": merged, "uncommitted": uncommitted, "has_remote": bool(remote),
                      # Only changes to tracked files block a merge; git itself refuses to overwrite untracked ones.
                      "original_dirty_now": bool(_git(repo, "status", "--porcelain", "--untracked-files=no", check=False).stdout.strip())})
    return {"workspace": data["workspace"], "original": data["original"], "repos": repos}


def merge(run_dir: str | Path, *, message: str) -> list[dict[str, Any]]:
    """Merge each branch into the original checkout's current branch. Refuses a dirty checkout."""
    st = status(run_dir) or {"repos": []}
    out = []
    for r in st["repos"]:
        repo = Path(r["repo"])
        if not r["branch_exists"] or not r["commits"]:
            out.append({"repo": str(repo), "result": "nothing to merge"})
            continue
        if r["merged"]:
            out.append({"repo": str(repo), "result": "already merged"})
            continue
        if r["original_dirty_now"]:
            out.append({"repo": str(repo), "result": "refused: the checkout has uncommitted changes; commit or stash them first"})
            continue
        res = _git(repo, "-c", "user.name=Software Factory", "-c", "user.email=factory@localhost", "merge", "--no-ff", "-m", message, r["branch"], check=False)
        if res.returncode != 0:
            _git(repo, "merge", "--abort", check=False)
            out.append({"repo": str(repo), "result": "conflicts: merge by hand", "detail": (res.stdout + res.stderr)[-1500:]})
        else:
            out.append({"repo": str(repo), "result": "merged"})
    return out


def open_pr(run_dir: str | Path, *, title: str, body: str) -> list[dict[str, Any]]:
    """Push each branch and open a pull request with gh (the person asked for it)."""
    st = status(run_dir) or {"repos": []}
    out = []
    gh = shutil.which("gh")
    for r in st["repos"]:
        repo = Path(r["repo"])
        if not r["branch_exists"] or not r["commits"]:
            out.append({"repo": str(repo), "result": "nothing to propose"})
            continue
        if not r["has_remote"]:
            out.append({"repo": str(repo), "result": "no remote to push to"})
            continue
        push = _git(repo, "push", "-u", "origin", r["branch"], check=False, timeout=300)
        if push.returncode != 0:
            out.append({"repo": str(repo), "result": "push failed", "detail": push.stderr[-800:]})
            continue
        if not gh:
            out.append({"repo": str(repo), "result": "pushed; open the pull request on your git host (gh is not installed)"})
            continue
        pr = subprocess.run([gh, "pr", "create", "--head", r["branch"], "--base", r["base_branch"], "--title", title, "--body", body],
                            cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False)
        out.append({"repo": str(repo), "result": "pull request opened" if pr.returncode == 0 else "pushed; pull request failed",
                    "url": pr.stdout.strip() if pr.returncode == 0 else None, "detail": pr.stderr[-800:] if pr.returncode else None})
    return out


def discard(run_dir: str | Path) -> list[dict[str, Any]]:
    data = load(run_dir)
    out = []
    if not data:
        return out
    for r in data["repos"]:
        repo = Path(r["repo"])
        _git(repo, "worktree", "remove", "--force", r["worktree"], check=False)
        _git(repo, "worktree", "prune", check=False)
        res = _git(repo, "branch", "-D", r["branch"], check=False)
        out.append({"repo": str(repo), "result": "discarded" if res.returncode == 0 else "worktree removed"})
    shutil.rmtree(Path(data["workspace"]), ignore_errors=True)
    return out


def prompt_section(run_dir: str | Path) -> str:
    data = load(run_dir)
    if not data:
        return ""
    lines = ["## You work on your own branch",
             f"This work happens in a separate worktree at `{data['workspace']}`, on its own branch; the person's own "
             f"checkout at `{data['original']}` is not touched and you must not change it."]
    for r in data["repos"]:
        lines.append(f"- `{r['repo']}` → worktree `{r['worktree']}`, branch `{r['branch']}` (from `{r['base'][:10]}` on `{r['base_branch']}`)")
    lines.append("Commands and paths in the factory's knowledge refer to the original checkout: run them in the matching "
                 "worktree folder instead. Do not switch branches, rebase, or push. Commit when it helps you; whatever is "
                 "left uncommitted is committed on the branch when the work ends, and the person decides whether to merge it "
                 "or open a pull request.")
    return "\n".join(lines)
