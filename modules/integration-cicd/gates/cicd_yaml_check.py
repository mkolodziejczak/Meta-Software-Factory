# /// script
# requires-python = ">=3.12"
# ///
"""CI configuration check: the workspace's CI files are valid YAML with the shape their platform needs.

Finds ``.github/workflows/*.yml|yaml`` and ``.gitlab-ci.yml`` in the run's workspace (the
repository, or the git repositories directly inside it) and checks each:

- it parses as YAML (with PyYAML, which the engine's interpreter has; without it only basic
  checks run and the reason says so);
- GitHub Actions: a mapping with ``on`` and ``jobs``; every job has ``runs-on`` (or ``uses`` for a
  reusable workflow) and, when it has ``steps``, each step has ``run`` or ``uses``;
- GitLab CI: a mapping with at least one job (a key that is not a keyword nor hidden ``.x``),
  each job with ``script``, ``trigger``, ``extends`` or ``run``;
- ``actionlint`` on the GitHub workflows when it is installed.

Fails when there is no CI file at all, or any file is invalid. It never contacts the CI host.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import ci_files, run  # noqa: E402
from _common import context, verdict  # noqa: E402

GITLAB_KEYWORDS = {"default", "include", "stages", "variables", "workflow", "image", "services", "cache", "before_script",
                   "after_script", "spec", "pages:deploy"}


def repos(ws: Path) -> list[Path]:
    if (ws / ".git").exists():
        return [ws]
    return [p for p in sorted(ws.iterdir()) if p.is_dir() and (p / ".git").exists()] if ws.is_dir() else []


def load(path: Path) -> tuple[Any, str | None, bool]:
    """(data, error, parsed_with_yaml)."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"cannot be read as UTF-8: {exc}", False
    if any(ln.startswith("\t") for ln in text.splitlines()):
        return None, "indents with a tab (YAML allows spaces only)", False
    try:
        import yaml  # noqa: PLC0415
    except ImportError:
        return None, None, False
    try:
        return yaml.safe_load(text), None, True
    except yaml.YAMLError as exc:
        return None, f"is not valid YAML: {str(exc).strip()[:400]}", True


def check_github(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["is not a mapping"]
    probs = []
    if "on" not in data and True not in data:  # YAML 1.1 reads a bare `on:` key as true
        probs.append("has no `on:` trigger")
    jobs = data.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return probs + ["has no `jobs:`"]
    for name, job in jobs.items():
        if not isinstance(job, dict):
            probs.append(f"job {name} is not a mapping")
            continue
        if "uses" not in job and "runs-on" not in job:
            probs.append(f"job {name} has no `runs-on`")
        steps = job.get("steps")
        if steps is not None:
            if not isinstance(steps, list) or not steps:
                probs.append(f"job {name}: `steps` is not a list of steps")
                continue
            for i, s in enumerate(steps, 1):
                if not isinstance(s, dict) or not ({"run", "uses"} & set(s)):
                    probs.append(f"job {name}, step {i} has neither `run` nor `uses`")
        elif "uses" not in job:
            probs.append(f"job {name} has no `steps`")
    return probs


def check_gitlab(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["is not a mapping"]
    probs = []
    jobs = {k: v for k, v in data.items() if isinstance(k, str) and k not in GITLAB_KEYWORDS and not k.startswith(".")}
    if not jobs and "include" not in data:
        return ["defines no job"]
    for name, job in jobs.items():
        if not isinstance(job, dict):
            probs.append(f"job {name} is not a mapping")
        elif not ({"script", "trigger", "extends", "run"} & set(job)):
            probs.append(f"job {name} has no `script`")
    stages = data.get("stages")
    if isinstance(stages, list):
        for name, job in jobs.items():
            if isinstance(job, dict) and job.get("stage") and job["stage"] not in stages and job["stage"] not in (".pre", ".post"):
                probs.append(f"job {name} uses stage {job['stage']!r}, which `stages:` does not list")
    return probs


def main() -> None:
    ctx = context()
    ws = Path(ctx.get("workspace") or ".")
    found: list[tuple[Path, str]] = []
    for repo in repos(ws):
        found += [(repo, f) for f in ci_files(repo)]
    if not found:
        verdict(False, f"no CI configuration found in {ws} (.github/workflows/*.yml or .gitlab-ci.yml)")
    problems: list[str] = []
    no_yaml = False
    for repo, rel in found:
        data, err, parsed = load(repo / rel)
        label = f"{repo.name}/{rel}" if repo != ws else rel
        if err:
            problems.append(f"{label} {err}")
            continue
        if not parsed:
            no_yaml = True
            continue
        for p in (check_github(data) if rel.startswith(".github/") else check_gitlab(data)):
            problems.append(f"{label} {p}")
    lint = shutil.which("actionlint")
    linted = False
    if lint and not problems:
        for repo in {r for r, rel in found if rel.startswith(".github/")}:
            code, out, err = run([lint, "-no-color"], repo, timeout=120)
            linted = True
            if code != 0:
                problems.append(f"actionlint in {repo.name}: " + (out or err).strip()[-1500:])
    files = [f"{r.name}/{f}" if r != ws else f for r, f in found]
    if problems:
        verdict(False, f"{len(problems)} problem(s) in the CI configuration: " + "; ".join(problems), detail={"files": files, "problems": problems})
    how = "parsed" + (", actionlint clean" if linted else "") if not no_yaml else "basic checks only (PyYAML is not available to parse)"
    verdict(True, f"{len(files)} CI file(s) valid ({how}): {', '.join(files)}", detail={"files": files, "actionlint": linted})


if __name__ == "__main__":
    main()
