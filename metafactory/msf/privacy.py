"""Keeping a factory out of the project's repositories.

Nothing is written to a file the project tracks: the exclusions go to ``.git/info/exclude``
of every repository the factory touches, which is local to the clone and never pushed. The
same patterns are used by the factory itself (``factory doctor`` and its pre-commit check),
so they live in one place: kernel/engine/swarm/privacy.py. This module applies them from the
metafactory's side, at placement time.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

MARK_BEGIN = "# >>> software factory (local only, never committed)"
MARK_END = "# <<< software factory"

def _kernel_patterns() -> list[str]:
    """The single list lives in the kernel (kernel/engine/swarm/privacy.py); read it from there."""
    import ast  # noqa: PLC0415

    from msf.catalog import repo_root  # noqa: PLC0415

    src = (repo_root() / "kernel" / "engine" / "swarm" / "privacy.py").read_text(encoding="utf-8")
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "PATTERNS" for t in node.targets):
            return list(ast.literal_eval(node.value))
    raise RuntimeError("PATTERNS not found in kernel privacy module")


PATTERNS = _kernel_patterns()


def git_dir(path: Path) -> Path | None:
    try:
        out = subprocess.run(["git", "-C", str(path), "rev-parse", "--absolute-git-dir"], capture_output=True, text=True, timeout=20, check=False)
    except OSError:
        return None
    if out.returncode != 0:
        return None
    return Path(out.stdout.strip())


def exclude(repo: Path, extra: list[str] | None = None) -> bool:
    """Write (or refresh) the factory block in the repo's info/exclude. False when not a git repo."""
    gd = git_dir(repo)
    if gd is None:
        return False
    f = gd / "info" / "exclude"
    f.parent.mkdir(parents=True, exist_ok=True)
    text = f.read_text(encoding="utf-8") if f.exists() else ""
    if MARK_BEGIN in text:
        start = text.index(MARK_BEGIN)
        end = text.find(MARK_END, start)
        text = text[:start] + text[end + len(MARK_END):] if end != -1 else text[:start]
        text = text.rstrip("\n") + ("\n" if text.strip() else "")
    block = "\n".join([MARK_BEGIN, *PATTERNS, *(extra or []), MARK_END]) + "\n"
    f.write_text(text + ("\n" if text and not text.endswith("\n") else "") + block, encoding="utf-8")
    return True


def place(factory_dir: Path, workspaces: list[Path]) -> dict[str, bool]:
    """Exclude the factory from every repository it lives in or serves."""
    done: dict[str, bool] = {}
    candidates = [factory_dir.parent, *workspaces]
    seen: set[str] = set()
    for c in candidates:
        gd = git_dir(c) if c.exists() else None
        if gd is None or str(gd) in seen:
            continue
        seen.add(str(gd))
        done[str(c)] = exclude(c)
    return done


def status_clean(repo: Path) -> list[str]:
    """Paths git would show as untracked/changed that belong to the factory (should be empty)."""
    out = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all"], capture_output=True, text=True, timeout=30, check=False)
    bad = []
    for line in out.stdout.splitlines():
        path = line[3:].strip().strip('"')
        if path.startswith(".factory") or "swarm__" in path or "/factory-" in path or path.startswith("factory-") or path in ("CLAUDE.local.md", "AGENTS.override.md"):
            bad.append(path)
    return bad
