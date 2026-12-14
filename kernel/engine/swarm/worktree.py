"""Isolation for parallel agents: git worktrees, or a plain directory copy.

Two agents editing one working tree produce a failure that looks exactly like
a model failure — half-applied edits, tests that pass alone and fail together —
and is not. ``ForeachPhase.isolation`` picks a strategy; this module carries it
out and, afterwards, brings the branches back.

``worktree`` is the right default for a git repo: cheap, and the join is a
real merge whose conflicts are visible. ``copy`` is the fallback for a
workspace that is not a repo (or spans several) at the cost of disk and a
diff-based join.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


class WorktreeError(RuntimeError):
    pass


@dataclass
class Isolated:
    path: Path
    branch: str | None  # None for copy isolation
    base: Path
    strategy: str


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and proc.returncode != 0:
        raise WorktreeError(f"git {' '.join(args)} failed in {cwd}:\n{proc.stderr or proc.stdout}")
    return proc


def is_git_repo(path: Path) -> bool:
    return _git(path, "rev-parse", "--is-inside-work-tree", check=False).returncode == 0


def current_branch(path: Path) -> str:
    return _git(path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def create(
    workspace: Path, run_dir: Path, *, label: str, strategy: str
) -> Isolated:
    """Give one branch of a fan-out its own copy of the workspace."""
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in label)[:40]
    target = run_dir / "isolated" / safe
    if target.exists():
        remove(Isolated(path=target, branch=f"swarm/{run_dir.name}/{safe}", base=workspace, strategy=strategy))
    target.parent.mkdir(parents=True, exist_ok=True)

    if strategy == "worktree":
        if not is_git_repo(workspace):
            raise WorktreeError(
                f"{workspace} is not a git repository — use isolation 'copy' for a "
                "non-git workspace"
            )
        branch = f"swarm/{run_dir.name}/{safe}"
        # A leftover branch from a crashed run must not block this one.
        _git(workspace, "branch", "-D", branch, check=False)
        _git(workspace, "worktree", "add", "-b", branch, str(target), "HEAD")
        return Isolated(path=target, branch=branch, base=workspace, strategy=strategy)

    if strategy == "copy":
        shutil.copytree(
            workspace,
            target,
            ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "__pycache__", ".builder", ".swarm"),
            symlinks=True,
        )
        return Isolated(path=target, branch=None, base=workspace, strategy=strategy)

    raise WorktreeError(f"unknown isolation strategy {strategy!r}")


def commit_all(iso: Isolated, message: str) -> str | None:
    """Commit everything in the isolated tree so the join has something to merge."""
    if iso.branch is None:
        return None
    _git(iso.path, "add", "-A")
    if _git(iso.path, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return None  # nothing changed
    _git(iso.path, "-c", "user.name=swarm", "-c", "user.email=swarm@local", "commit", "-q", "-m", message)
    return _git(iso.path, "rev-parse", "HEAD").stdout.strip()


@dataclass
class MergeResult:
    ok: bool
    conflicts: list[str]
    message: str


def merge_back(iso: Isolated) -> MergeResult:
    """Merge an isolated branch into the workspace's checked-out branch.

    A conflict aborts the merge and reports the files, leaving the workspace
    clean; the join phase (an agent or a script) decides what to do about it.
    Never force-resolves — a silently "resolved" conflict is a corrupted build.
    """
    if iso.strategy == "copy":
        return MergeResult(ok=False, conflicts=[], message="copy isolation has no automatic join; use a join phase")
    assert iso.branch
    commit_all(iso, f"swarm: work from {iso.path.name}")
    proc = _git(iso.base, "merge", "--no-ff", "--no-edit", iso.branch, check=False)
    if proc.returncode == 0:
        return MergeResult(ok=True, conflicts=[], message=proc.stdout.strip())
    conflicts = [
        line.strip()
        for line in _git(iso.base, "diff", "--name-only", "--diff-filter=U", check=False).stdout.splitlines()
        if line.strip()
    ]
    _git(iso.base, "merge", "--abort", check=False)
    return MergeResult(
        ok=False,
        conflicts=conflicts,
        message=f"merge of {iso.branch} conflicted in {len(conflicts)} file(s); aborted",
    )


def diff_of(iso: Isolated) -> str:
    """The isolated tree's changes as a patch — what a judge reads in a debate."""
    if iso.branch is None:
        return "(copy isolation: diff unavailable)"
    commit_all(iso, f"swarm: snapshot {iso.path.name}")
    base = _git(iso.base, "rev-parse", "HEAD").stdout.strip()
    return _git(iso.path, "diff", f"{base}..HEAD", check=False).stdout


def remove(iso: Isolated) -> None:
    if iso.strategy == "worktree" and iso.branch:
        _git(iso.base, "worktree", "remove", "--force", str(iso.path), check=False)
        _git(iso.base, "worktree", "prune", check=False)
    if iso.path.exists():
        shutil.rmtree(iso.path, ignore_errors=True)
