"""Shared toolkit for the factory's deterministic gates (core module).

Gates find what to run in this order: the run's own artifacts (``build_status``,
``test_commands``, ``baseline``: what a pipeline's setup phase produced), then the factory's
project knowledge (``<factory>/knowledge/build_status.json`` written by Configure, and
``knowledge/baseline.json``). So the same gate works inside a gated pipeline and as a
``check`` on a prose process step.

Originally the Builder harness's toolkit.

Ported from Builder-Harness ``builder_floor.py`` / ``builder_iso.py``. Every
subprocess here is argv-only (no ``shell=True``), UTF-8 decoded, routed through
``resolve_bash`` so a bare ``bash`` cannot wedge on WSL, and time-bounded so a
floor check can never hang the run.

Gate contract (see ``swarm.spec.GateOutcome``): read ``SWARM_GATE_CONTEXT`` from
the environment, do the work, and print ONE JSON line on stdout as the last
line: ``{"passed": bool, "reason": str, "detail": {}, "artifacts": {}, "vars": {}}``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError, ValueError):
        pass


def context() -> dict[str, Any]:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    if not raw:
        verdict(False, "SWARM_GATE_CONTEXT is not set — this script must be run by the swarm engine")
    return json.loads(raw)  # type: ignore[arg-type]


def verdict(
    passed: bool,
    reason: str,
    *,
    detail: dict[str, Any] | None = None,
    artifacts: dict[str, str] | None = None,
    vars: dict[str, Any] | None = None,  # noqa: A002
) -> None:
    print(
        json.dumps(
            {
                "passed": passed,
                "reason": reason,
                "detail": detail or {},
                "artifacts": artifacts or {},
                "vars": vars or {},
            },
            default=str,
        ),
        flush=True,
    )
    sys.exit(0)


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def artifact_path(ctx: dict[str, Any], artifact_id: str) -> Path | None:
    p = ctx.get("artifacts", {}).get(artifact_id)
    if not p and ctx.get("item_id"):
        p = ctx.get("artifacts", {}).get(f"{artifact_id}[{ctx['item_id']}]")
    return Path(p) if p else None


def read_json(path: Path | None) -> Any:
    if not path or not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------------------
# Shell discipline
# ---------------------------------------------------------------------------

BUILD_FLOOR_TIMEOUT_S = 1800
TEST_FLOOR_TIMEOUT_S = 2700


def resolve_bash(argv: list[str]) -> list[str]:
    """Rewrite a bare ``bash`` to Git Bash on Windows.

    Unqualified ``bash`` is usually WSL's, which lives in a different filesystem
    namespace than the ``/c/...`` MSYS paths these commands use — it hangs.
    """
    if not argv or argv[0] != "bash":
        return argv
    for candidate in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files (x86)\Git\bin\bash.exe",
    ):
        if Path(candidate).is_file():
            return [candidate, *argv[1:]]
    return argv


def valid_argv(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(a, str) for a in value)


@dataclass
class CmdResult:
    repo: str
    returncode: int | None
    tail: str
    timed_out: bool = False


def project_env() -> dict[str, str]:
    """The environment for the PROJECT's commands: without the factory engine's own Python
    environment (gates run inside it), so `uv`, `pip`, `python` see the project's, not the engine's."""
    env = dict(os.environ)
    venv = env.pop("VIRTUAL_ENV", None)
    for k in ("PYTHONHOME", "PYTHONPATH", "UV_PROJECT_ENVIRONMENT", "CONDA_PREFIX", "SWARM_GATE_CONTEXT"):
        env.pop(k, None)
    exe_dir = str(Path(sys.executable).parent)
    parts = env.get("PATH", "").split(os.pathsep)
    drop = {exe_dir.lower()}
    if venv:
        drop |= {str(Path(venv) / d).lower() for d in ("Scripts", "bin")}
    env["PATH"] = os.pathsep.join(p for p in parts if p and p.rstrip("\\/").lower() not in drop)
    return env


def resolve_executable(argv: list[str], env: dict[str, str]) -> list[str]:
    """Windows: `npm`, `npx`, `pnpm`, `yarn`… are `.cmd` shims a bare name cannot launch."""
    if not argv or os.name != "nt" or Path(argv[0]).suffix:
        return argv
    import shutil  # noqa: PLC0415

    found = shutil.which(argv[0], path=env.get("PATH"))
    return [found, *argv[1:]] if found else argv


def run_cmd(repo: str, argv: list[str], cwd: str | None, timeout_s: int) -> CmdResult:
    env = project_env()
    try:
        proc = subprocess.run(
            resolve_executable(resolve_bash(argv), env),
            cwd=cwd or None,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return CmdResult(repo, None, f"timed out after {timeout_s}s", timed_out=True)
    except OSError as exc:
        return CmdResult(repo, None, f"could not launch: {exc}")
    output = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
    return CmdResult(repo, proc.returncode, output[-4000:])


# ---------------------------------------------------------------------------
# build_status.json → per-surface commands
# ---------------------------------------------------------------------------


def load_build_commands(path: Path | None) -> list[dict[str, Any]]:
    data = read_json(path)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, list) or not repos:
        verdict(
            False,
            f"build_status.json at {path} has no 'repos' list — the setup agent did not "
            "report a runnable build command",
        )
    return repos  # type: ignore[return-value]


_STACK_TEST_COMMAND: dict[str, list[str]] = {
    "go": ["go", "test", "./..."],
    "pytest": ["pytest", "-q"],
    "python": ["pytest", "-q"],
    "uv": ["uv", "run", "pytest", "-q"],
    "npm": ["npm", "test", "--", "--watch=false"],
    "pnpm": ["pnpm", "test"],
    "yarn": ["yarn", "test"],
    "flutter": ["flutter", "test"],
    "dart": ["dart", "test"],
    "cargo": ["cargo", "test"],
    "dotnet": ["dotnet", "test"],
    "mvn": ["mvn", "-q", "test"],
    "gradle": ["gradle", "test"],
}
_LAUNCHER_SUFFIXES = (".exe", ".bat", ".cmd", ".ps1", ".com")


def _strip_launcher(name: str) -> str:
    for s in _LAUNCHER_SUFFIXES:
        if name.endswith(s):
            return name[: -len(s)]
    return name


def _stack_for(build_command: list[str]) -> str | None:
    for token in build_command:
        base = _strip_launcher(Path(str(token)).name.lower())
        if base in _STACK_TEST_COMMAND:
            return base
    return None


_MISSING = object()


def derive_test_commands(build_commands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prefer what the setup agent REPORTED; fall back to the stack table only
    when a surface omits ``test_command`` entirely. An explicit null is honoured
    as "no runnable test command here"."""
    out = []
    for entry in build_commands:
        repo = str(entry.get("repo") or entry.get("cwd") or "?")
        cwd = entry.get("cwd")
        reported = entry.get("test_command", _MISSING)
        if reported is _MISSING:
            bc = entry.get("build_command")
            stack = _stack_for(bc) if isinstance(bc, list) else None
            test_command = list(_STACK_TEST_COMMAND[stack]) if stack else None
        elif valid_argv(reported):
            test_command = list(reported)  # type: ignore[arg-type]
        else:
            test_command = None
        e2e = entry.get("e2e_command")
        smoke = entry.get("smoke_command")
        out.append(
            {
                "repo": repo,
                "cwd": cwd,
                "test_command": test_command,
                "e2e_command": list(e2e) if valid_argv(e2e) else None,  # type: ignore[arg-type]
                "smoke_command": list(smoke) if valid_argv(smoke) else None,  # type: ignore[arg-type]
            }
        )
    return out


# ---------------------------------------------------------------------------
# Test floor
# ---------------------------------------------------------------------------

_FAILURE_PATTERNS = (
    re.compile(r"--- FAIL: (\S+)"),  # go
    re.compile(r"^FAILED (\S+)", re.MULTILINE),  # pytest short summary
    re.compile(r"^ERROR (\S+)", re.MULTILINE),  # pytest collection errors
    re.compile(r"(\S+::\S+)\s+FAILED", re.MULTILINE),  # pytest verbose
    re.compile(r"^\s*✕\s+(.+?)\s*$", re.MULTILINE),  # jest
    re.compile(r"(.+?) \[E\]"),  # flutter / dart
    re.compile(r"^\s*✘\s+(.+?)\s*$", re.MULTILINE),  # playwright / vitest
    re.compile(r"^\s*(\d+\)) (.+)$", re.MULTILINE),  # mocha / playwright numbered
)
_MAX_TOKEN = 160


def extract_failures(text: str) -> set[str]:
    tokens: set[str] = set()
    for pattern in _FAILURE_PATTERNS:
        for m in pattern.finditer(text or ""):
            token = m.group(m.lastindex or 1).strip()
            if token:
                tokens.add(token[:_MAX_TOKEN])
    return tokens


@dataclass
class FloorResult:
    ran: bool
    failures: set[str] = field(default_factory=set)
    per_repo: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def run_floor(commands: list[dict[str, Any]], key: str, *, timeout_s: int = TEST_FLOOR_TIMEOUT_S) -> FloorResult:
    """Run each surface's ``key`` command (test_command / e2e_command /
    smoke_command); collect failing tokens prefixed with the repo."""
    result = FloorResult(ran=False)
    for entry in commands:
        repo = str(entry.get("repo") or "?")
        argv = entry.get(key)
        if not valid_argv(argv):
            result.skipped.append(repo)
            continue
        result.ran = True
        r = run_cmd(repo, argv, entry.get("cwd"), timeout_s)  # type: ignore[arg-type]
        if r.timed_out:
            result.failures.add(f"{repo}::timeout")
        elif r.returncode is None:
            result.failures.add(f"{repo}::launch-error")
        else:
            repo_failures = {f"{repo}::{t}" for t in extract_failures(r.tail)}
            if r.returncode != 0 and not repo_failures:
                repo_failures.add(f"{repo}::nonzero-exit")
            result.failures |= repo_failures
        result.per_repo.append({"repo": repo, "returncode": r.returncode, "tail": r.tail[-1500:]})
    return result


def run_build_floor(commands: list[dict[str, Any]]) -> list[str]:
    """Every reported build command must exit 0. Returns failure descriptions."""
    failures: list[str] = []
    for entry in commands:
        repo = str(entry.get("repo") or entry.get("cwd") or "?")
        argv = entry.get("build_command")
        if not valid_argv(argv):
            failures.append(f"{repo}: no valid build_command argv array")
            continue
        r = run_cmd(repo, argv, entry.get("cwd"), BUILD_FLOOR_TIMEOUT_S)  # type: ignore[arg-type]
        if r.timed_out:
            failures.append(
                f"{repo}: build did not finish within {BUILD_FLOOR_TIMEOUT_S}s — likely a shell "
                "that hung (bare `bash` resolving to the wrong shell) rather than a slow compile."
            )
        elif r.returncode is None:
            failures.append(f"{repo}: {r.tail}")
        elif r.returncode != 0:
            failures.append(f"{repo}: build exited {r.returncode}\n{r.tail[-800:]}")
    return failures


# ---------------------------------------------------------------------------
# Factory knowledge fallbacks
# ---------------------------------------------------------------------------


def factory_root() -> Path:
    """gates/ sits directly in the factory folder."""
    return Path(__file__).resolve().parent.parent


def knowledge_path(name: str) -> Path:
    return factory_root() / "knowledge" / name


def build_status_path(ctx: dict[str, Any]) -> Path | None:
    p = artifact_path(ctx, "build_status")
    if p and p.is_file():
        return p
    k = knowledge_path("build_status.json")
    return k if k.is_file() else None


def build_commands(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Per-surface commands; fails the gate with a clear reason when nothing is known yet."""
    if ctx.get("run_dir") and not _CTX_RUN_DIR:
        _CTX_RUN_DIR.append(ctx["run_dir"])
    p = build_status_path(ctx)
    if p is None:
        verdict(False, "no build commands known: run Configure first (it writes knowledge/build_status.json), "
                "or give the pipeline a setup phase that produces build_status")
    return _absolute_cwds(load_build_commands(p))


_CTX_RUN_DIR: list[str] = []


def _absolute_cwds(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Relative cwds in knowledge are relative to the folder that holds the factory; on a run that
    works on its own branch, a cwd in the original checkout becomes the same folder in its worktree."""
    base = factory_root().parent
    out = []
    for e in entries:
        e = dict(e)
        cwd = e.get("cwd")
        if cwd and not Path(cwd).is_absolute():
            e["cwd"] = str((base / cwd).resolve())
        if e.get("cwd") and _CTX_RUN_DIR:
            e["cwd"] = remap_to_worktree(e["cwd"], _CTX_RUN_DIR[0])
        out.append(e)
    return out


def remap_to_worktree(path: str, run_dir: str) -> str:
    f = Path(run_dir) / "branches.json"
    if not f.exists():
        return path
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        return path
    p = Path(path).resolve()
    for r in data.get("repos", []):
        try:
            rel = p.relative_to(Path(r["repo"]).resolve())
        except ValueError:
            continue
        return str(Path(r["worktree"]) / rel)
    return path


def test_commands(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    if ctx.get("run_dir") and not _CTX_RUN_DIR:
        _CTX_RUN_DIR.append(ctx["run_dir"])
    p = artifact_path(ctx, "test_commands")
    data = read_json(p) if p else None
    if isinstance(data, dict) and isinstance(data.get("repos"), list):
        return _absolute_cwds(data["repos"])
    return derive_test_commands(build_commands(ctx))


def baseline_failures(ctx: dict[str, Any]) -> tuple[set[str], str]:
    """Pre-existing failures and where they came from (run artifact, this run's folder, knowledge)."""
    for label, p in (("run artifact", artifact_path(ctx, "baseline")),
                     ("this run", Path(ctx["run_dir"]) / "baseline.json"),
                     ("knowledge", knowledge_path("baseline.json"))):
        if p and p.is_file():
            data = read_json(p) or {}
            return set(data.get("failures", [])), label
    return set(), "none"
