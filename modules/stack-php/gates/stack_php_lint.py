# /// script
# requires-python = ">=3.12"
# ///
"""PHP static check in every surface with a `composer.json`.

With a PHPStan config (`phpstan.neon` / `phpstan.neon.dist`) and PHPStan installed in
`vendor/bin`, runs PHPStan on the changed PHP files; otherwise `php -l` (syntax check) on each
changed PHP file. Only files changed in the working tree (vs HEAD, plus untracked) are checked;
outside git every PHP file outside `vendor/` is. Skips when PHP files are unchanged or the tools
are missing. Passes with "no php surface" when there is none.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import build_commands, context, log, verdict  # noqa: E402

STACK = "php"
MANIFESTS = ("composer.json",)
TIMEOUT_S = 600
FINDING = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^:\n]+?\.php):\d+:", re.MULTILINE)
# php -l on each file given; prints failures as `<file>:<line>:<message>` like PHPStan's raw format.
LINT_EACH = r"""
$rc = 0;
foreach (array_slice($argv, 1) as $f) {
    $o = [];
    exec(escapeshellarg(PHP_BINARY) . ' -l ' . escapeshellarg($f) . ' 2>&1', $o, $c);
    if ($c !== 0) {
        $msg = trim(implode(' ', $o));
        $line = preg_match('/on line (\d+)/', $msg, $m) ? $m[1] : '0';
        echo $f, ':', $line, ':', $msg, PHP_EOL;
        $rc = 1;
    }
}
exit($rc);
"""


def command(cwd: Path, changed: set[Path] | None) -> list[str] | None:
    if changed is None:
        files = [p for p in cwd.rglob("*.php") if "vendor" not in p.relative_to(cwd).parts]
    else:
        files = [p for p in changed if p.suffix == ".php" and p.is_file() and p.is_relative_to(cwd.resolve())
                 and "vendor" not in p.relative_to(cwd.resolve()).parts]
    if not files:
        return None
    names = [str(p) for p in sorted(files)]
    phpstan = shutil.which("phpstan", path=str(cwd / "vendor" / "bin"))
    if phpstan and any((cwd / c).is_file() for c in ("phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon")):
        return [phpstan, "analyse", "--error-format=raw", "--no-progress", "--", *names]
    php = shutil.which("php")
    return [php, "-r", LINT_EACH, "--", *names] if php else None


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
