# /// script
# requires-python = ">=3.12"
# ///
"""JavaScript/TypeScript lint: the project's own ESLint on the files changed in the working tree,
in every surface with a `package.json` and an ESLint config (eslint.config.* or .eslintrc*), using
`eslint` from `node_modules/.bin` (searched from the surface upwards).

Only changed files (vs HEAD, plus untracked) are linted, so a brownfield codebase's existing
findings never block new work; only errors count, warnings do not. Passes with "no javascript
surface" when no surface has ESLint configured, and skips a surface outside git, with nothing
changed, or without ESLint installed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import build_commands, context, log, verdict  # noqa: E402

STACK = "javascript"
MANIFESTS = ("eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts",
             "eslint.config.mts", "eslint.config.cts", ".eslintrc", ".eslintrc.*")
TIMEOUT_S = 600
FINDING = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^:\n]+?\.(?:js|jsx|mjs|cjs|ts|tsx|mts|cts|vue)):\d+:\d+: error", re.MULTILINE)
EXTENSIONS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue"}
JS_ONLY = {".js", ".jsx", ".mjs", ".cjs"}
# Runs ESLint with the JSON formatter and prints one `file:line:col: error message [rule]` line per error.
ESLINT_ERRORS = (
    "import json, os, subprocess, sys\n"
    "p = subprocess.run(sys.argv[1:], capture_output=True, text=True, encoding='utf-8', errors='replace')\n"
    "try:\n"
    "    results = json.loads(p.stdout)\n"
    "except ValueError:\n"
    "    sys.stdout.write((p.stdout or '') + '\\n' + (p.stderr or ''))\n"
    "    sys.exit(p.returncode or 2)\n"
    "errors = 0\n"
    "for r in results:\n"
    "    for m in r.get('messages', []):\n"
    "        if m.get('severity') == 2:\n"
    "            errors += 1\n"
    "            print(f\"{os.path.relpath(r['filePath'])}:{m.get('line', 0)}:{m.get('column', 0)}: error {m.get('message', '').splitlines()[0] if m.get('message') else ''} [{m.get('ruleId') or 'fatal'}]\")\n"
    "sys.exit(1 if errors else 0)\n"
)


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
    if changed is None or not (cwd / "package.json").is_file():
        return None
    root = cwd.resolve()
    exts = EXTENSIONS
    if not any(root.glob("eslint.config.*")):
        # Legacy .eslintrc: an explicitly passed .ts/.vue file is parsed even when the config has
        # no parser for it, so only pass those when the config mentions one.
        legacy = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in root.glob(".eslintrc*") if p.is_file())
        exts = EXTENSIONS if ("typescript" in legacy or "vue" in legacy) else JS_ONLY
    files = sorted(str(p.relative_to(root)) for p in changed
                   if p.suffix in exts and p.is_file() and p.is_relative_to(root)
                   and "node_modules" not in p.parts)
    eslint = node_bin("eslint", cwd) if files else None
    return [sys.executable, "-c", ESLINT_ERRORS, eslint, "--format", "json", *files] if eslint else None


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
