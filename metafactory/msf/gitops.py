"""A factory's own git repository (inside the factory folder, never the project's).

Two branches make upgrade and harvest a matter of ordinary git:

- ``upstream`` holds exactly what the metafactory generated, one commit per generation;
- ``main`` is the factory as it is used and specialised.

Upgrading commits a new generation onto ``upstream`` and merges it into ``main`` (git's
three-way merge does the work). Harvesting diffs ``upstream`` against ``main``: everything the
factory changed locally since its last generation.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

IDENT = ["-c", "user.name=Software Factory", "-c", "user.email=factory@localhost", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]


class GitError(Exception):
    pass


def git(repo: Path, *args: str, check: bool = True, timeout: int = 120) -> str:
    proc = subprocess.run(["git", *IDENT, "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def init(factory_dir: Path, message: str) -> None:
    git(factory_dir, "init", "-q", "-b", "upstream")
    git(factory_dir, "add", "-A")
    git(factory_dir, "commit", "-q", "-m", message)
    git(factory_dir, "checkout", "-q", "-b", "main")


def is_repo(factory_dir: Path) -> bool:
    return (factory_dir / ".git").exists()


def dirty(factory_dir: Path) -> list[str]:
    return [line for line in git(factory_dir, "status", "--porcelain").splitlines() if line.strip()]


def commit_all(factory_dir: Path, message: str) -> bool:
    git(factory_dir, "add", "-A")
    if not git(factory_dir, "status", "--porcelain").strip():
        return False
    git(factory_dir, "commit", "-q", "-m", message)
    return True
