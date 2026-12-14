# /// script
# requires-python = ">=3.12"
# ///
"""GitHub CI status (advisory): the latest Actions run on each workspace repository's current branch.

For every workspace repository (the factory's workspaces, else the run's workspace and the git
repositories directly inside it) it asks ``gh run list --branch <branch> --limit 1 --json
status,conclusion,headSha,workflowName,url``.

- passes when ``gh`` is missing or not signed in, when a repository has no GitHub remote or no
  CI run, or when the latest run is still going (each with its reason);
- fails only when the latest run on the branch concluded red (failure, timed_out, cancelled,
  startup_failure, action_required) on the commit that is checked out locally; a red run on
  another commit (local work not pushed yet) is reported as ``stale-red`` and passes.

``vars.ci_status`` is one of ``green``, ``red``, ``stale-red``, ``pending``, ``unknown``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError, ValueError):
        pass

RED = {"failure", "timed_out", "cancelled", "startup_failure", "action_required"}
TIMEOUT_S = 60


def verdict(passed: bool, reason: str, **kw: Any) -> None:
    print(json.dumps({"passed": passed, "reason": reason, "detail": kw.get("detail", {}), "artifacts": {}, "vars": kw.get("vars", {})}, default=str), flush=True)
    sys.exit(0)


def run(argv: list[str], cwd: Path) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return p.returncode, (p.stdout or "") + ("\n" + p.stderr if p.returncode and p.stderr else "")


def factory_root() -> Path:
    return Path(__file__).resolve().parent.parent


def workspace_repos(ctx: dict[str, Any]) -> list[Path]:
    """The factory's workspaces (factory.yaml), else the run's workspace and git repos directly in it."""
    out: list[Path] = []
    cfg = factory_root() / "factory.yaml"
    if cfg.is_file():
        try:
            import yaml  # noqa: PLC0415 — the engine's interpreter has it; stdlib-only runs fall back below

            data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
            for w in data.get("workspaces") or []:
                if isinstance(w, dict) and w.get("path"):
                    out.append((factory_root().parent / w["path"]).resolve())
        except Exception:  # noqa: BLE001
            out = []
    if not out and ctx.get("workspace"):
        ws = Path(ctx["workspace"])
        out = [ws] if (ws / ".git").exists() else sorted(p for p in ws.iterdir() if p.is_dir() and (p / ".git").exists()) if ws.is_dir() else []
    return [p for p in out if p.is_dir()]


def main() -> None:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    ctx = json.loads(raw) if raw else {}
    gh = shutil.which("gh")
    if not gh:
        verdict(True, "gh (GitHub CLI) is not installed; CI status not checked", vars={"ci_status": "unknown"})
    repos = workspace_repos(ctx)
    if not repos:
        verdict(True, "no workspace git repository found; CI status not checked", vars={"ci_status": "unknown"})
    code, out = run([gh, "auth", "status"], repos[0])
    if code != 0:
        verdict(True, "gh is not signed in (run `gh auth login`); CI status not checked", detail={"gh": out[-500:]}, vars={"ci_status": "unknown"})

    per_repo: dict[str, dict[str, Any]] = {}
    for repo in repos:
        code, branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo)
        branch = branch.strip()
        if code != 0 or not branch or branch == "HEAD":
            per_repo[repo.name] = {"state": "unknown", "why": "not on a branch"}
            continue
        _, head = run(["git", "rev-parse", "HEAD"], repo)
        code, out = run([gh, "run", "list", "--branch", branch, "--limit", "1", "--json", "status,conclusion,headSha,workflowName,url"], repo)
        if code != 0:
            per_repo[repo.name] = {"branch": branch, "state": "unknown", "why": out.strip()[-300:] or "gh run list failed"}
            continue
        try:
            runs = json.loads(out or "[]")
        except json.JSONDecodeError:
            runs = []
        if not runs:
            per_repo[repo.name] = {"branch": branch, "state": "unknown", "why": "no CI run on this branch"}
            continue
        r = runs[0]
        info = {"branch": branch, "workflow": r.get("workflowName"), "url": r.get("url"),
                "status": r.get("status"), "conclusion": r.get("conclusion"),
                "head_matches": bool(head.strip()) and r.get("headSha") == head.strip()}
        if r.get("status") != "completed":
            info["state"] = "pending"
        elif (r.get("conclusion") or "") in RED:
            info["state"] = "red"
        else:
            info["state"] = "green"
        if not info["head_matches"]:
            # CI judged another commit (local work not pushed yet): report it, do not fail on it.
            info["why"] = "latest CI run is for another commit than the local HEAD (not pushed yet?)"
            if info["state"] == "red":
                info["state"] = "stale-red"
        per_repo[repo.name] = info

    states = {v["state"] for v in per_repo.values()}
    overall = next((s for s in ("red", "pending", "stale-red", "green") if s in states), "unknown")
    summary = "; ".join(f"{k}@{v.get('branch', '?')}: {v['state']}" + (f" ({v.get('conclusion')}, {v.get('url')})" if v["state"] == "red" else "") for k, v in per_repo.items())
    if overall == "red":
        verdict(False, f"CI is red: {summary}. Read the failing run (`gh run view <id> --log-failed`) and fix the cause.",
                detail={"repos": per_repo}, vars={"ci_status": overall})
    verdict(True, f"CI {overall}: {summary}", detail={"repos": per_repo}, vars={"ci_status": overall})


if __name__ == "__main__":
    main()
