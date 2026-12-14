"""Shared helpers for the Explore gates (workflow-explore module). Not a gate itself.

Stdlib only. Every git call is argv-only, UTF-8 decoded and time-bounded.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Never project source: dependency trees, build output, caches, agent/factory folders.
EXCLUDED_DIRS = {
    ".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv", ".next", ".nuxt",
    "target", "vendor", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "coverage",
    ".nyc_output", "bin", "obj", ".gradle", ".dart_tool", ".idea", ".vscode",
    ".claude", ".codex", ".pi", ".github-copilot", ".cursor", ".gemini", ".factory",
}

# Tokens an analyst spends per file at each depth, and what one analyst can carry.
TOKENS_PER_FILE = {"quick": 200, "standard": 500, "deep": 1000}
PARTITION_BUDGET = {"quick": 30_000, "standard": 60_000, "deep": 80_000}
MAX_PARTITIONS = {"quick": 8, "standard": 16, "deep": 32}

# Manifest / config file -> stack hint.
STACK_MARKERS = {
    "package.json": "node", "tsconfig.json": "typescript", "pnpm-workspace.yaml": "pnpm-monorepo",
    "pyproject.toml": "python", "requirements.txt": "python", "setup.py": "python",
    "go.mod": "go", "Cargo.toml": "rust", "pom.xml": "java-maven", "build.gradle": "jvm-gradle",
    "build.gradle.kts": "jvm-gradle", "pubspec.yaml": "dart-flutter", "Gemfile": "ruby",
    "composer.json": "php", "mix.exs": "elixir", "Package.swift": "swift",
    "Dockerfile": "docker", "docker-compose.yml": "docker-compose", "compose.yaml": "docker-compose",
    "Makefile": "make", "CMakeLists.txt": "cmake",
}

# Files that are not worth an analyst's budget.
LOW_SIGNAL_SUFFIXES = (
    ".lock", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".pdf", ".zip", ".gz",
    ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".mp3", ".min.js", ".map", ".snap",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git(repo: Path | str, *args: str, timeout: int = 60) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(repo), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return proc.returncode, (proc.stdout or "").strip()


def is_git_repo(path: Path) -> bool:
    return (path / ".git").exists()


def head_sha(repo: Path) -> str | None:
    rc, out = git(repo, "rev-parse", "HEAD")
    return out if rc == 0 and out else None


def branch(repo: Path) -> str | None:
    rc, out = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    return out if rc == 0 and out else None


def is_dirty(repo: Path) -> bool:
    rc, out = git(repo, "status", "--porcelain", "--untracked-files=no")
    return rc == 0 and bool(out)


def _excluded(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    return any(p in EXCLUDED_DIRS or p.startswith("tmp_") for p in parts[:-1])


def list_files(root: Path, ignore: Path | None = None) -> list[str]:
    """Tracked + untracked-not-ignored files (git), else a filtered walk. Relative, '/' separated."""
    files: list[str] = []
    if is_git_repo(root):
        rc, out = git(root, "ls-files", "--cached", "--others", "--exclude-standard", timeout=120)
        if rc == 0:
            files = [f for f in out.splitlines() if f]
    if not files:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS and not d.startswith("tmp_")]
            for name in filenames:
                files.append(os.path.relpath(os.path.join(dirpath, name), root).replace("\\", "/"))
    ignore_rel = None
    if ignore is not None:
        try:
            ignore_rel = ignore.resolve().relative_to(root.resolve()).as_posix() + "/"
        except ValueError:
            ignore_rel = None
    return [
        f for f in files
        if not _excluded(f)
        and not (ignore_rel and f.startswith(ignore_rel))
        and not f.lower().endswith(LOW_SIGNAL_SUFFIXES)
    ]


def factory_root() -> Path:
    return Path(__file__).resolve().parent.parent


def project_dir() -> Path:
    """The folder that holds the factory; workspace paths are recorded relative to it."""
    return factory_root().parent


def rel_or_abs(path: Path) -> str:
    try:
        return path.resolve().relative_to(project_dir().resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def resolve_recorded(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else (project_dir() / p).resolve()


def repos_in_scope(ctx: dict[str, Any]) -> list[Path]:
    """The run's git repositories; else the workspace itself; else its git children."""
    seen: list[Path] = []
    for r in ctx.get("repos") or []:
        p = Path(r).resolve()
        if p.is_dir() and p not in seen:
            seen.append(p)
    if seen:
        return seen
    ws = Path(ctx.get("workspace") or ".").resolve()
    if is_git_repo(ws):
        return [ws]
    kids = sorted(p.parent.resolve() for p in ws.glob("*/.git"))
    return kids or [ws]


def repo_ids(repos: list[Path]) -> dict[Path, str]:
    """Short, unique, path-safe ids for repositories (folder names, de-duplicated)."""
    out: dict[Path, str] = {}
    used: set[str] = set()
    for r in repos:
        base = "".join(c if c.isalnum() or c in "-_." else "-" for c in (r.name or "repo")).strip("-") or "repo"
        rid, n = base, 1
        while rid in used:
            n += 1
            rid = f"{base}-{n}"
        used.add(rid)
        out[r] = rid
    return out


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
