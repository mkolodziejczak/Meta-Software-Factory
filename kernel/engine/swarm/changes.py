"""What a run changed in the code.

At run creation the engine snapshots every git repository in the workspace WITHOUT touching it:
``git stash create`` turns the dirty working tree into a dangling commit (nothing is stashed,
nothing changes on disk), or HEAD when the tree is clean; untracked files are listed. Later the
run's changes are the working tree against that base, plus untracked files that were not there
at the start. Commits the run made are included (the diff is against the base commit), and
anything belonging to the factory is left out.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BASE_FILE = "changes_base.json"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".factory", ".metafactory", "vendor"}
MAX_DIFF_BYTES = 400_000


def _git(repo: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)


def find_repos(workspace: Path, depth: int = 2) -> list[Path]:
    """The workspace itself when it is a repository; otherwise repositories up to `depth` below it."""
    workspace = workspace.resolve()
    top = _git(workspace, "rev-parse", "--show-toplevel")
    if top.returncode == 0 and top.stdout.strip():
        return [Path(top.stdout.strip()).resolve()]
    found: list[Path] = []

    def walk(d: Path, level: int) -> None:
        if level > depth:
            return
        try:
            children = sorted(c for c in d.iterdir() if c.is_dir() and c.name not in SKIP_DIRS)
        except OSError:
            return
        for c in children:
            if (c / ".git").exists():
                found.append(c.resolve())
            else:
                walk(c, level + 1)

    walk(workspace, 1)
    return found


def _factory_path(path: str) -> bool:
    from swarm import privacy  # noqa: PLC0415

    return privacy._is_factory_path(path)  # noqa: SLF001 — one definition of "belongs to the factory"


def snapshot(workspace: str | Path, run_dir: str | Path) -> list[dict[str, Any]]:
    """Record each repository's starting point. Never modifies a repository."""
    repos = []
    for repo in find_repos(Path(workspace)):
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        if not head:
            continue  # a repository without commits: nothing to diff against
        stash = _git(repo, "stash", "create").stdout.strip()
        untracked = [p for p in _git(repo, "ls-files", "--others", "--exclude-standard").stdout.splitlines() if p and not _factory_path(p)]
        repos.append({"path": str(repo), "head": head, "base": stash or head, "dirty": bool(stash), "untracked": untracked})
    try:
        (Path(run_dir) / BASE_FILE).write_text(json.dumps({"repos": repos}, indent=1), encoding="utf-8")
    except OSError:
        pass
    return repos


@dataclass
class FileChange:
    path: str
    status: str  # added | modified | deleted | renamed
    additions: int = 0
    deletions: int = 0
    binary: bool = False


@dataclass
class RepoChanges:
    repo: str
    name: str
    base: str
    head_now: str
    commits: list[dict[str, str]] = field(default_factory=list)
    files: list[FileChange] = field(default_factory=list)
    diff: str = ""
    truncated: bool = False
    error: str | None = None


def _numstat(repo: Path, base: str) -> dict[str, tuple[int, int, bool]]:
    out: dict[str, tuple[int, int, bool]] = {}
    for line in _git(repo, "diff", "--numstat", "-M", base).stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add, rem, path = parts[0], parts[1], parts[-1]
        if " => " in path:
            path = path.split(" => ")[-1].replace("}", "").strip()
        binary = add == "-"
        out[path] = (0 if binary else int(add), 0 if binary else int(rem), binary)
    return out


def changes(run_dir: str | Path) -> list[RepoChanges]:
    base_file = Path(run_dir) / BASE_FILE
    if not base_file.exists():
        return []
    data = json.loads(base_file.read_text(encoding="utf-8"))
    out: list[RepoChanges] = []
    for r in data.get("repos", []):
        repo = Path(r["path"])
        rc = RepoChanges(repo=str(repo), name=repo.name, base=r["base"], head_now="")
        if not repo.exists():
            rc.error = "repository no longer exists"
            out.append(rc)
            continue
        rc.head_now = _git(repo, "rev-parse", "HEAD").stdout.strip()
        if rc.head_now and rc.head_now != r["head"]:
            log = _git(repo, "log", "--format=%H%x1f%s%x1f%an%x1f%aI", f"{r['head']}..{rc.head_now}").stdout
            rc.commits = [dict(zip(("sha", "subject", "author", "at"), line.split("\x1f"))) for line in log.splitlines() if line]
        stats = _numstat(repo, r["base"])
        status_map = {}
        for line in _git(repo, "diff", "--name-status", "-M", r["base"]).stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                code = parts[0][:1]
                status_map[parts[-1]] = {"A": "added", "D": "deleted", "R": "renamed"}.get(code, "modified")
        diff = _git(repo, "diff", "-M", r["base"]).stdout
        start_untracked = set(r.get("untracked", []))
        new_files = [p for p in _git(repo, "ls-files", "--others", "--exclude-standard").stdout.splitlines()
                     if p and p not in start_untracked and not _factory_path(p)]
        for p in new_files:
            nd = _git(repo, "diff", "--no-index", "--", _null(), p)
            diff += nd.stdout
            text = nd.stdout
            adds = sum(1 for ln in text.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
            stats[p] = (adds, 0, "Binary files" in text)
            status_map[p] = "added"
        for path, (a, d, b) in sorted(stats.items()):
            if _factory_path(path):
                continue
            rc.files.append(FileChange(path=path, status=status_map.get(path, "modified"), additions=a, deletions=d, binary=b))
        diff = _strip_factory_hunks(diff)
        if len(diff.encode("utf-8")) > MAX_DIFF_BYTES:
            diff = diff.encode("utf-8")[:MAX_DIFF_BYTES].decode("utf-8", "ignore")
            rc.truncated = True
        rc.diff = diff
        out.append(rc)
    return out


def _null() -> str:
    import os  # noqa: PLC0415

    return "NUL" if os.name == "nt" else "/dev/null"


def _strip_factory_hunks(diff: str) -> str:
    """Drop whole file sections that belong to the factory."""
    keep: list[str] = []
    skipping = False
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            path = line.rstrip().split(" b/", 1)[-1]
            skipping = _factory_path(path)
        if not skipping:
            keep.append(line)
    return "".join(keep)


def summary(run_dir: str | Path) -> dict[str, Any]:
    """Counts only (cheap enough for lists): files, additions, deletions, commits."""
    files = adds = dels = commits = 0
    for rc in changes(run_dir):
        files += len(rc.files)
        adds += sum(f.additions for f in rc.files)
        dels += sum(f.deletions for f in rc.files)
        commits += len(rc.commits)
    return {"files": files, "additions": adds, "deletions": dels, "commits": commits}
