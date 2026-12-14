"""Keeping the factory out of the project's repositories.

The factory lives next to (or above) the project's repositories and is never part of them. Every
path it may create inside a workspace is excluded through ``.git/info/exclude`` (local to the
clone, never committed or pushed), and ``factory doctor`` / the ``privacy_check`` gate verify
nothing of the factory is tracked, staged or visible.

The metafactory applies the same patterns at placement (metafactory/msf/privacy.py); a test
there keeps both lists equal.
"""

from __future__ import annotations

import fnmatch
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

MARK_BEGIN = "# >>> software factory (local only, never committed)"
MARK_END = "# <<< software factory"

PATTERNS = [
    "/.factory/",
    ".claude/agents/swarm__*",
    ".codex/agents/swarm__*",
    ".github/agents/swarm__*",
    ".pi/agents/swarm__*",
    ".claude/agents/factory-*",
    ".claude/skills/factory-*/",
    ".codex/agents/factory-*",
    ".agents/skills/factory-*/",
    ".github/agents/factory-*",
    ".github/skills/factory-*/",
    ".github/instructions/factory.instructions.md",
    ".pi/agents/factory-*",
    ".pi/skills/factory-*/",
    ".pi/prompts/factory-*",
    "CLAUDE.local.md",
    ".claude/settings.local.json",
    "AGENTS.override.md",
    ".factory-*",
]

# Path fragments that mark a file as the factory's (for checking what git shows / tracks).
MARKERS = (".factory/", "swarm__", "/factory-", "factory.instructions.md", "CLAUDE.local.md", "AGENTS.override.md")


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)


def git_dir(path: Path) -> Path | None:
    try:
        out = git(path, "rev-parse", "--absolute-git-dir")
    except OSError:
        return None
    return Path(out.stdout.strip()) if out.returncode == 0 else None


def repo_root(path: Path) -> Path | None:
    out = git(path, "rev-parse", "--show-toplevel")
    return Path(out.stdout.strip()) if out.returncode == 0 else None


def exclude(repo: Path, extra: list[str] | None = None) -> bool:
    """Write (or refresh) the factory block in the repository's info/exclude."""
    gd = git_dir(repo)
    if gd is None:
        return False
    f = gd / "info" / "exclude"
    f.parent.mkdir(parents=True, exist_ok=True)
    text = f.read_text(encoding="utf-8") if f.exists() else ""
    if MARK_BEGIN in text:
        start = text.index(MARK_BEGIN)
        end = text.find(MARK_END, start)
        text = text[:start] + (text[end + len(MARK_END):] if end != -1 else "")
        text = text.rstrip("\n") + ("\n" if text.strip() else "")
    block = "\n".join([MARK_BEGIN, *PATTERNS, *(extra or []), MARK_END]) + "\n"
    f.write_text(text + ("\n" if text and not text.endswith("\n") else "") + block, encoding="utf-8")
    return True


def is_excluded(repo: Path) -> bool:
    gd = git_dir(repo)
    if gd is None:
        return False
    f = gd / "info" / "exclude"
    return f.exists() and MARK_BEGIN in f.read_text(encoding="utf-8") and all(p in f.read_text(encoding="utf-8") for p in PATTERNS)


def _is_factory_path(path: str) -> bool:
    p = path.replace("\\", "/").strip('"')
    if any(m in f"/{p}" for m in MARKERS):
        return True
    return any(fnmatch.fnmatch(p, pat.strip("/").rstrip("*") + "*") for pat in PATTERNS if not pat.endswith("/"))


@dataclass
class RepoReport:
    repo: Path
    excluded: bool
    tracked: list[str] = field(default_factory=list)
    visible: list[str] = field(default_factory=list)
    hook: str = "none"

    @property
    def ok(self) -> bool:
        return self.excluded and not self.tracked and not self.visible


def check_repo(repo: Path) -> RepoReport:
    rep = RepoReport(repo=repo, excluded=is_excluded(repo))
    rep.tracked = [p for p in git(repo, "ls-files").stdout.splitlines() if _is_factory_path(p)]
    status = git(repo, "status", "--porcelain", "--untracked-files=all").stdout.splitlines()
    rep.visible = [line[3:] for line in status if _is_factory_path(line[3:])]
    gd = git_dir(repo)
    hook = gd / "hooks" / "pre-commit" if gd else None
    if hook and hook.exists():
        rep.hook = "factory" if HOOK_MARK in hook.read_text(encoding="utf-8", errors="replace") else "other"
    return rep


def staged_factory_paths(repo: Path) -> list[str]:
    return [p for p in git(repo, "diff", "--cached", "--name-only").stdout.splitlines() if _is_factory_path(p)]


HOOK_MARK = "software-factory privacy hook"
HOOK = """#!/bin/sh
# software-factory privacy hook: refuses commits that contain the private software factory.
# Installed locally by `factory doctor --install-hook`; .git/hooks is never pushed.
bad=$(git diff --cached --name-only | grep -E '(^|/)\\.factory/|swarm__|(^|/)factory-|factory\\.instructions\\.md|CLAUDE\\.local\\.md|AGENTS\\.override\\.md')
if [ -n "$bad" ]; then
  echo "refusing to commit files of the private software factory:" >&2
  echo "$bad" >&2
  exit 1
fi
exit 0
"""


def install_hook(repo: Path) -> str:
    """Install the pre-commit privacy hook unless the repo already has a hook of its own."""
    gd = git_dir(repo)
    if gd is None:
        return "not a git repository"
    hooks_path = git(repo, "config", "--get", "core.hooksPath").stdout.strip()
    if hooks_path:
        return f"skipped: the repository uses core.hooksPath={hooks_path}"
    hook = gd / "hooks" / "pre-commit"
    if hook.exists() and HOOK_MARK not in hook.read_text(encoding="utf-8", errors="replace"):
        return "skipped: a pre-commit hook already exists (add the factory check to it by hand)"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(HOOK, encoding="utf-8", newline="\n")
    try:
        hook.chmod(0o755)
    except OSError:
        pass
    return "installed"
