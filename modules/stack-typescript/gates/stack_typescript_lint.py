# /// script
# requires-python = ">=3.12"
# ///
"""TypeScript static check: `tsc --noEmit -p tsconfig.json` in every TypeScript surface (a
`tsconfig.json` in the surface's cwd), with the project's own `tsc` from `node_modules/.bin`
(searched from the surface upwards, so hoisted workspaces work).

Fails only on type errors in files changed in the working tree (vs HEAD, plus untracked files),
so errors that were already there in a brownfield codebase do not block new work. Outside git
every error counts. Passes with "no typescript surface" when the project has none, and skips a
surface whose dependencies are not installed.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import build_commands, context, log, verdict  # noqa: E402

STACK = "typescript"
MANIFESTS = ("tsconfig.json",)
TIMEOUT_S = 900
FINDING = re.compile(r"^(?P<file>[^\s(][^(\n]*?\.(?:ts|tsx|mts|cts|js|jsx|mjs|cjs|vue))\(\d+,\d+\): error TS", re.MULTILINE)


def node_bin(name: str, cwd: Path) -> str | None:
    for d in (cwd, *cwd.parents):
        b = d / "node_modules" / ".bin"
        if b.is_dir():
            hit = shutil.which(name, path=str(b))
            if hit:
                return hit
        if (d / ".git").exists():
            break
    return None


def command(cwd: Path, changed: set[Path] | None) -> list[str] | None:
    tsc = node_bin("tsc", cwd)
    return [tsc, "--noEmit", "--pretty", "false", "-p", "tsconfig.json"] if tsc else None


# --- shared body (identical in every stack_*_lint.py gate) ---------------------------------


def run(argv: list[str], cwd: Path) -> tuple[int | None, str]:
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {TIMEOUT_S}s"
    except OSError as exc:
        return None, f"could not launch {argv[0]}: {exc}"
    return proc.returncode, f"{proc.stdout or ''}\n{proc.stderr or ''}"


def changed_files(cwd: Path) -> set[Path] | None:
    """Absolute paths changed vs HEAD plus untracked files in the repo holding cwd; None outside git."""
    code, top = run(["git", "rev-parse", "--show-toplevel"], cwd)
    if code != 0:
        return None
    root = Path(top.strip().splitlines()[0])
    code, out = run(["git", "-c", "core.quotepath=off", "status", "--porcelain=v1", "--untracked-files=all"], cwd)
    if code != 0:
        return None
    files = set()
    for line in out.splitlines():
        if len(line) < 4 or "D" in line[:2]:
            continue
        files.add((root / line[3:].split(" -> ")[-1].strip().strip('"')).resolve())
    return files


def in_changed(file: str, cwd: Path, changed: set[Path]) -> bool:
    p = Path(file.strip())
    candidates = [p] if p.is_absolute() else [cwd / p, *(parent / p for parent in cwd.parents)]
    return any(c.resolve() in changed for c in candidates)


def line_of(text: str, start: int) -> str:
    end = text.find("\n", start)
    return text[text.rfind("\n", 0, start) + 1: end if end != -1 else len(text)].strip()


ctx = context()
surfaces = [e for e in build_commands(ctx)
            if e.get("cwd") and any(next(Path(e["cwd"]).glob(m), None) for m in MANIFESTS)]
if not surfaces:
    verdict(True, f"no {STACK} surface")
failures: list[str] = []
notes: list[str] = []
for e in surfaces:
    repo, cwd = str(e.get("repo") or e["cwd"]), Path(e["cwd"])
    changed = changed_files(cwd)
    argv = command(cwd, changed)
    if argv is None:
        notes.append(f"{repo}: nothing to check or check tool not installed, skipped")
        continue
    code, output = run(argv, cwd)
    log(f"{STACK} static check {repo}: exit {code}")
    if code == 0:
        continue
    if code is None:
        failures.append(f"{repo}: {output}")
        continue
    findings = list(FINDING.finditer(output))
    mine = findings if changed is None else [m for m in findings if in_changed(m.group("file"), cwd, changed)]
    if mine:
        where = "" if changed is None else " in files you changed"
        lines = list(dict.fromkeys(line_of(output, m.start()) for m in mine))
        failures.append(f"{repo}: {len(lines)} finding(s){where}\n" + "\n".join(lines[:25]))
    elif not findings:
        failures.append(f"{repo}: the {STACK} check exited {code} without "
                        f"findings it could attribute to a file\n{output.strip()[-1200:]}")
    else:
        notes.append(f"{repo}: {len(findings)} pre-existing finding(s) in files you did not change (not blocking)")
if failures:
    verdict(False, f"{STACK} static check failed in {len(failures)} surface(s)", detail={"failures": failures, "notes": notes})
verdict(True, f"{STACK} static check clean in {len(surfaces)} surface(s)", detail={"notes": notes})
