"""CI/CD: CI status of every workspace repository and work branch, failure logs, deployments.

Routes (mounted at /api/m/integration-cicd):

    GET /health                               CLIs installed (gh, glab), workspaces
    GET /status?refresh=false                 per workspace: platform, branch, default branch,
                                              latest pipelines of both (cached ~30 s)
    GET /jobs?workspace=<id>&run=<id>         the jobs of one pipeline / workflow run
    GET /logs?workspace=<id>&run=<id>&full=0  the failed jobs' log (excerpt, or full up to 400 kB)
    GET /work/{run_id}                        the CI of a work run's own branch(es), when pushed
    GET /deployments                          deployment history (knowledge/deployments.json)
                                              and which deploy stages are set up

CLI (agentic access parity): ``factory ci status [--json] [--refresh]``,
``factory ci logs <run url or id> [--workspace id] [--full]``, ``factory ci deployments [--json]``.

The reading itself lives in the factory's ``gates/_cicd.py`` (stdlib), shared with the Fix CI
and Deploy pipelines' gates, so pages, CLI and pipelines agree.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

MID = "integration-cicd"
TTL_S = 30
_cache: dict[tuple, tuple[float, Any]] = {}
_lock = threading.Lock()
_lib_mod: Any = None


def lib() -> Any:
    """The shared toolkit, loaded from the factory's gates folder."""
    global _lib_mod
    if _lib_mod is None:
        from swarm import factory  # noqa: PLC0415

        path = factory.gates_dir() / "_cicd.py"
        spec = importlib.util.spec_from_file_location("factory_cicd_lib", path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"CI/CD toolkit missing: {path}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["factory_cicd_lib"] = mod
        spec.loader.exec_module(mod)
        _lib_mod = mod
    return _lib_mod


def _cached(key: tuple, fn: Any, refresh: bool = False, ttl: float = TTL_S) -> Any:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and not refresh and now - hit[0] < ttl:
            return hit[1]
    value = fn()
    with _lock:
        _cache[key] = (time.monotonic(), value)
    return value


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _workspaces(cfg: Any) -> list[dict[str, Any]]:
    return [{"id": w.id, "path": p} for w, p in cfg.workspace_paths()]


def tools() -> dict[str, bool]:
    L = lib()
    return {p: bool(L.tool(p)) for p in L.PROVIDERS}


def _branch_ci(L: Any, provider: str, repo: Path, branch: str | None, limit: int) -> dict[str, Any]:
    out: dict[str, Any] = {"branch": branch, "runs": [], "latest": None, "state": "none", "error": None}
    if not branch:
        out["error"] = "not on a branch"
        return out
    try:
        runs = L.list_runs(provider, repo, branch, limit)
    except L.CiError as exc:
        out["error"] = str(exc)
        return out
    out["runs"] = runs
    if runs:
        head_sha = runs[0].get("sha")
        latest = [r for r in runs if r.get("sha") == head_sha]
        out["latest"] = runs[0]
        out["state"] = L.overall(latest)
        out["latest_commit"] = head_sha
        out["latest_runs"] = latest
    return out


def repo_status(ws: dict[str, Any], limit: int = 8) -> dict[str, Any]:
    L = lib()
    path = Path(ws["path"])
    e: dict[str, Any] = {"id": ws["id"], "path": str(path), "provider": None, "platform": None, "provider_why": "",
                         "cli": None, "cli_installed": False, "ci_files": [], "remote": None, "branch": None, "head": None,
                         "default_branch": None, "current": None, "default": None, "error": None}
    if not path.is_dir():
        e["error"] = f"workspace folder not found: {path}"
        return e
    if L.git(["rev-parse", "--is-inside-work-tree"], path) != "true":
        e["error"] = "not a git repository"
        return e
    provider, why = L.detect(path)
    e.update(provider=provider, provider_why=why, platform=L.PLATFORM.get(provider or ""), ci_files=L.ci_files(path),
             remote=L.remote_url(path), branch=L.current_branch(path), head=L.head(path))
    if not provider:
        return e
    e["cli"] = L.CLI[provider]
    e["cli_installed"] = bool(L.tool(provider))
    e["default_branch"] = L.default_branch(path, provider if e["cli_installed"] else None)
    if not e["cli_installed"]:
        return e
    e["current"] = _branch_ci(L, provider, path, e["branch"], limit)
    if e["default_branch"] and e["default_branch"] != e["branch"]:
        e["default"] = _branch_ci(L, provider, path, e["default_branch"], limit)
    else:
        e["default"] = e["current"]
    err = (e["current"] or {}).get("error")
    if err and err != "not on a branch":
        e["error"] = err
    return e


def status(cfg: Any, refresh: bool = False, limit: int = 8) -> dict[str, Any]:
    def build() -> dict[str, Any]:
        rows = [repo_status(w, limit) for w in _workspaces(cfg)]
        red = [r["id"] for r in rows if (r.get("default") or {}).get("state") == "failing"]
        return {"tools": tools(), "workspaces": rows, "default_red": red, "checked_at": lib().now_iso()}

    return _cached(("status", limit), build, refresh)


def _pick(cfg: Any, workspace: str | None, run_ref: str | None = None) -> dict[str, Any]:
    wss = _workspaces(cfg)
    if workspace:
        hit = [w for w in wss if w["id"] == workspace]
        if not hit:
            raise KeyError(workspace)
        return hit[0]
    if len(wss) == 1:
        return wss[0]
    if run_ref:
        # A run URL names its repository: match it against each workspace's remote.
        L = lib()
        for w in wss:
            _, path = L.remote_parts(L.remote_url(w["path"]))
            if path and f"/{path}/" in run_ref:
                return w
    raise ValueError("several workspaces: say which one with workspace=<id>")


def _provider(ws: dict[str, Any]) -> str:
    L = lib()
    provider, why = L.detect(ws["path"])
    if not provider:
        raise L.CiError(f"no CI platform for {ws['id']}: {why}")
    return provider


def run_jobs(cfg: Any, workspace: str | None, run_ref: str) -> dict[str, Any]:
    L = lib()
    ws = _pick(cfg, workspace, run_ref)
    rid = L.run_id_from(run_ref)
    provider = _provider(ws)
    return _cached(("jobs", ws["id"], rid), lambda: {"workspace": ws["id"], "run": rid, "provider": provider,
                                                     "jobs": L.jobs(provider, ws["path"], rid)}, ttl=15)


def run_logs(cfg: Any, workspace: str | None, run_ref: str, full: bool = False) -> dict[str, Any]:
    L = lib()
    ws = _pick(cfg, workspace, run_ref)
    rid = L.run_id_from(run_ref)
    provider = _provider(ws)
    text = _cached(("log", ws["id"], rid), lambda: L.failed_log(provider, ws["path"], rid), ttl=120)
    return {"workspace": ws["id"], "run": rid, "provider": provider, "full": full,
            "text": text if full else L.excerpt(text), "lines": len(text.splitlines()), "empty": not text.strip()}


def _runs_dir() -> Path:
    from swarm import factory  # noqa: PLC0415

    env = os.environ.get("SWARM_RUNS")
    return Path(env).resolve() if env else factory.root() / "runs"


def work_ci(run_id: str, refresh: bool = False) -> dict[str, Any]:
    """The CI of a work run's own branch(es): nothing until the branch is on the remote."""
    L = lib()
    if not run_id.replace("-", "").replace("_", "").isalnum():
        raise KeyError(run_id)
    d = _runs_dir() / run_id
    if not d.is_dir():
        raise KeyError(run_id)
    f = d / "branches.json"
    if not f.is_file():
        return {"run_id": run_id, "isolated": False, "repos": []}
    data = json.loads(f.read_text(encoding="utf-8"))

    def build() -> dict[str, Any]:
        repos = []
        for r in data.get("repos") or []:
            repo, branch = Path(r["repo"]), r["branch"]
            row: dict[str, Any] = {"repo": repo.name, "path": str(repo), "branch": branch, "pushed": False,
                                   "provider": None, "platform": None, "ci": None, "error": None}
            repos.append(row)
            if not repo.is_dir():
                row["error"] = "repository folder not found"
                continue
            row["pushed"] = L.pushed(repo, branch)
            provider, why = L.detect(repo)
            row.update(provider=provider, platform=L.PLATFORM.get(provider or ""))
            if not row["pushed"]:
                continue
            if not provider:
                row["error"] = why
                continue
            if not L.tool(provider):
                row["error"] = f"the {L.CLI_NAME[provider]} is not installed on the machine running the factory"
                continue
            row["ci"] = _branch_ci(L, provider, repo, branch, 5)
        return {"run_id": run_id, "isolated": True, "repos": repos}

    return _cached(("work", run_id), build, refresh, ttl=20)


def deployments() -> dict[str, Any]:
    L = lib()
    cfg = L.deploy_config()
    items = list(reversed(L.load_deployments()))
    stages = {s: {"deploy": cfg[f"deploy_{s}_command"], "smoke": cfg[f"smoke_{s}_command"]} for s in ("staging", "production")}
    last = {}
    for s in ("staging", "production"):
        last[s] = next((d for d in items if d.get("environment") == s and d.get("result") == "success"), None)
    return {"stages": stages, "rollback": cfg["rollback_command"], "configured": any(v["deploy"] for v in stages.values()),
            "deployments": items[:200], "last_success": last}


def register(ctx: Any) -> None:
    from fastapi import APIRouter, HTTPException, Query  # noqa: PLC0415

    r = APIRouter()

    def _err(exc: Exception) -> HTTPException:
        L = lib()
        if isinstance(exc, KeyError):
            return HTTPException(404, f"not found: {exc.args[0]!r}")
        if isinstance(exc, ValueError):
            return HTTPException(400, str(exc))
        if isinstance(exc, L.CiError):
            return HTTPException(502, str(exc))
        return HTTPException(500, str(exc))

    @r.get("/health")
    def _health() -> dict[str, Any]:
        return {"ok": True, "tools": tools(), "workspaces": [w["id"] for w in _workspaces(ctx.config)]}

    @r.get("/status")
    def _status(refresh: bool = False, limit: int = Query(8, ge=1, le=30)) -> dict[str, Any]:
        return status(ctx.config, refresh, limit)

    @r.get("/jobs")
    def _jobs(run: str, workspace: str | None = None) -> dict[str, Any]:
        try:
            return run_jobs(ctx.config, workspace, run)
        except (KeyError, ValueError, lib().CiError) as exc:
            raise _err(exc) from exc

    @r.get("/logs")
    def _logs(run: str, workspace: str | None = None, full: bool = False) -> dict[str, Any]:
        try:
            return run_logs(ctx.config, workspace, run, full)
        except (KeyError, ValueError, lib().CiError) as exc:
            raise _err(exc) from exc

    @r.get("/work/{run_id}")
    def _work(run_id: str, refresh: bool = False) -> dict[str, Any]:
        try:
            return work_ci(run_id, refresh)
        except KeyError as exc:
            raise _err(exc) from exc

    @r.get("/deployments")
    def _deployments() -> dict[str, Any]:
        return deployments()

    ctx.add_router(r)

    # Deploy commands: seeded from the profile's answers, changeable at runtime (Factory > Modules),
    # read by the deploy gates from runs/module_settings.json.
    ctx.set_settings({
        "deploy_staging_command": {"type": "string", "default": ctx.answer("deploy_staging_command", "") or "",
                                   "label": "Deploy to staging (command)", "help": "Run by a shell in the workspace. Empty = no staging stage."},
        "smoke_staging_command": {"type": "string", "default": ctx.answer("smoke_staging_command", "") or "",
                                  "label": "Staging smoke check (command or URL)", "help": "A URL must answer below 400; a command must exit 0."},
        "deploy_production_command": {"type": "string", "default": ctx.answer("deploy_production_command", "") or "",
                                      "label": "Deploy to production (command)", "help": "Empty = no production stage."},
        "smoke_production_command": {"type": "string", "default": ctx.answer("smoke_production_command", "") or "",
                                     "label": "Production smoke check (command or URL)", "help": "A URL must answer below 400; a command must exit 0."},
        "rollback_command": {"type": "string", "default": ctx.answer("rollback_command", "") or "",
                             "label": "Roll production back (command)", "help": "Runs when production's smoke check fails. Empty = roll back by hand."},
    })

    def setup(p: Any) -> None:
        sub = p.add_subparsers(dest="ci_cmd", metavar="status|logs|deployments")
        s = sub.add_parser("status", help="the latest pipelines of each workspace repository (current and default branch)")
        s.add_argument("--json", action="store_true", help="print JSON")
        s.add_argument("--refresh", action="store_true", help="ask the CI host now instead of the last 30 seconds' answer")
        lg = sub.add_parser("logs", help="the failed jobs' log of one pipeline / workflow run")
        lg.add_argument("run", help="the run's URL or id")
        lg.add_argument("--workspace", "-w", default=None, help="workspace id (needed with several workspaces and a bare id)")
        lg.add_argument("--full", action="store_true", help="the whole failed log, not an excerpt")
        lg.add_argument("--json", action="store_true", help="print JSON")
        dp = sub.add_parser("deployments", help="the deployment history and the deploy stages that are set up")
        dp.add_argument("--json", action="store_true", help="print JSON")

    def run(args: Any) -> int:
        cmd = getattr(args, "ci_cmd", None) or "status"
        L = lib()
        if cmd == "status":
            data = status(ctx.config, refresh=getattr(args, "refresh", False))
            if getattr(args, "json", False):
                print(json.dumps(data, indent=2, default=str))
                return 0
            if not data["workspaces"]:
                print("this factory has no workspaces")
            for w in data["workspaces"]:
                print(f"== {w['id']}  {w.get('platform') or 'no CI platform'}" + (f"  ({w['provider_why']})" if w.get("provider_why") else ""))
                if w.get("provider") and not w.get("cli_installed"):
                    print(f"   install the {L.CLI_NAME[w['provider']]} ({L.CLI_URL[w['provider']]}) and sign in to see pipelines")
                if w.get("error"):
                    print(f"   {w['error']}")
                seen = set()
                for label, b in (("current", w.get("current")), ("default", w.get("default"))):
                    if not b or b.get("branch") in seen:
                        continue
                    seen.add(b.get("branch"))
                    print(f"   {b['branch']} ({label}): {b['state']}")
                    for x in b.get("runs", [])[:5]:
                        dur = f" {x['duration_s']}s" if x.get("duration_s") is not None else ""
                        print(f"     {x['state']:<9} {x['name']}  {str(x.get('sha') or '')[:8]}{dur}  {x.get('url') or x['id']}")
            if data["default_red"]:
                print(f"\ndefault branch red in: {', '.join(data['default_red'])}  (see `factory ci logs <run url>`)")
            return 1 if data["default_red"] else 0
        if cmd == "logs":
            try:
                data = run_logs(ctx.config, args.workspace, args.run, args.full)
            except KeyError as exc:
                print(f"no workspace {exc.args[0]!r}")
                return 2
            except (ValueError, L.CiError) as exc:
                print(f"error: {exc}")
                return 1
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                print(data["text"] if not data["empty"] else "(no failed job log for this run)")
            return 0
        if cmd == "deployments":
            data = deployments()
            if args.json:
                print(json.dumps(data, indent=2))
                return 0
            for s, st in data["stages"].items():
                print(f"{s}: " + (f"deploy `{st['deploy']}`" if st["deploy"] else "not set up") + (f", smoke `{st['smoke']}`" if st["smoke"] else ""))
            print(f"rollback: {data['rollback'] or 'not set up'}\n")
            if not data["deployments"]:
                print("no deployments recorded yet")
            for d in data["deployments"][:30]:
                sha = next(iter((d.get("commits") or {}).values()), "")[:8]
                print(f"{d.get('at', '')}  {d.get('environment', '?'):<10} {d.get('result', '?'):<15} {sha}  run {d.get('run_id', '')}")
            return 0
        print(f"unknown: ci {cmd}")
        return 2

    ctx.add_command("ci", "CI/CD: pipelines of the workspace repositories, failed job logs, deployments", setup, run)
