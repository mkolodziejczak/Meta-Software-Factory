# /// script
# requires-python = ">=3.12"
# ///
"""CI parity (advisory): every command recorded in build_status still starts with a runnable program.

Reads the per-surface commands (the run's ``build_status`` artifact, else
``knowledge/build_status.json`` written by Configure) and checks that the first word of every
``build_command`` / ``test_command`` / ``e2e_command`` / ``smoke_command`` is an executable on
PATH, or a file in the surface's working directory. It runs nothing.

Advisory: when no commands are known yet it passes with that reason. It fails only when a
recorded command can no longer start, which means local runs no longer reproduce CI.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import build_status_path, context, load_build_commands, verdict  # noqa: E402

KEYS = ("build_command", "test_command", "e2e_command", "smoke_command")


def runnable(program: str, cwd: str | None) -> bool:
    if shutil.which(program):
        return True
    p = Path(program)
    candidates = [p] if p.is_absolute() else ([Path(cwd) / p] if cwd else []) + [p]
    for c in candidates:
        if c.is_file():
            return True
        if shutil.which(str(c)):
            return True
        for suffix in (".exe", ".cmd", ".bat", ".ps1", ".sh"):
            if c.with_name(c.name + suffix).is_file():
                return True
    return False


def main() -> None:
    ctx = context()
    path = build_status_path(ctx)
    if path is None:
        verdict(True, "no build commands recorded yet (run Configure); CI parity not checked", vars={"ci_parity": "unknown"})
    entries = load_build_commands(path)
    # Knowledge cwds are relative to the folder holding the factory; a run artifact's to the workspace.
    if path.parent.name == "knowledge":
        base: Path | None = path.parent.parent.parent
    else:
        base = Path(ctx["workspace"]) if ctx.get("workspace") else None
    missing: list[dict[str, str]] = []
    checked = 0
    for e in entries:
        cwd = e.get("cwd")
        if cwd and not Path(cwd).is_absolute() and base is not None:
            cwd = str((base / cwd).resolve())
        for key in KEYS:
            argv = e.get(key)
            if not argv:
                continue
            if isinstance(argv, str):
                argv = argv.split()
            if not isinstance(argv, list) or not argv or not isinstance(argv[0], str):
                missing.append({"repo": str(e.get("repo", "?")), "key": key, "program": repr(argv), "why": "not an argv list"})
                continue
            checked += 1
            if not runnable(argv[0], cwd):
                missing.append({"repo": str(e.get("repo", "?")), "key": key, "program": argv[0], "why": "not found on PATH or in the workspace"})
    if missing:
        lines = "; ".join(f"{m['repo']}.{m['key']}: {m['program']} ({m['why']})" for m in missing)
        verdict(False, f"{len(missing)} recorded command(s) cannot start: {lines}. Install the tool or re-run Configure.",
                detail={"missing": missing, "source": str(path)}, vars={"ci_parity": "broken"})
    verdict(True, f"all {checked} recorded command(s) start with a runnable program", detail={"source": str(path)}, vars={"ci_parity": "ok"})


if __name__ == "__main__":
    main()
