"""GitHub integration: open issues per workspace, through the `gh` CLI.

Routes (mounted at /api/m/integration-github):

    GET /health                                   gh installed / signed in, workspaces known
    GET /issues?workspace=<id>&state=open         issues of one workspace, or of all when omitted
    GET /issues/{number}?workspace=<id>           one issue with body and comments
    GET /repo                                     per workspace: GitHub repository, branch, CI of its head

CLI (agentic access parity): ``factory issues [--workspace id] [--state open] [--number N] [--json]``,
``factory github-status [--json]``.

Everything goes through ``gh`` run in the workspace's folder, so it uses whatever account the
person signed in with (``gh auth login``) and the repository's own remote. Nothing here writes
to GitHub.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

LIST_FIELDS = "number,title,labels,url,updatedAt"
VIEW_FIELDS = "number,title,body,labels,url,state,author,comments,createdAt,updatedAt"
TIMEOUT_S = 30
STATES = ("open", "closed", "all")


class GhError(Exception):
    pass


def _gh() -> str | None:
    return shutil.which("gh")


def _run_gh(args: list[str], cwd: Path) -> Any:
    gh = _gh()
    if not gh:
        raise GhError("gh (GitHub CLI) is not installed on the machine running the factory")
    try:
        p = subprocess.run([gh, *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired as exc:
        raise GhError(f"gh timed out after {TIMEOUT_S}s") from exc
    except OSError as exc:
        raise GhError(f"gh could not start: {exc}") from exc
    if p.returncode != 0:
        raise GhError((p.stderr or p.stdout or f"gh exited {p.returncode}").strip()[-600:])
    try:
        return json.loads(p.stdout or "null")
    except json.JSONDecodeError as exc:
        raise GhError(f"gh returned something that is not JSON: {p.stdout[:200]!r}") from exc


def _workspaces(cfg: Any) -> list[dict[str, Any]]:
    return [{"id": w.id, "path": str(p), "shape": w.shape} for w, p in cfg.workspace_paths()]


def _pick(cfg: Any, workspace: str | None) -> list[dict[str, Any]]:
    wss = _workspaces(cfg)
    if workspace:
        wss = [w for w in wss if w["id"] == workspace]
        if not wss:
            raise KeyError(workspace)
    return wss


def list_issues(cfg: Any, workspace: str | None = None, state: str = "open", limit: int = 50) -> list[dict[str, Any]]:
    """One entry per workspace: {id, path, issues, error}. A failing workspace never hides the others."""
    if state not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}")
    out = []
    for w in _pick(cfg, workspace):
        entry = {**w, "issues": [], "error": None}
        if not Path(w["path"]).is_dir():
            entry["error"] = f"workspace folder not found: {w['path']}"
        else:
            try:
                entry["issues"] = _run_gh(["issue", "list", "--state", state, "--json", LIST_FIELDS, "--limit", str(limit)], Path(w["path"])) or []
            except GhError as exc:
                entry["error"] = str(exc)
        out.append(entry)
    return out


def get_issue(cfg: Any, number: int, workspace: str | None = None) -> dict[str, Any]:
    wss = _pick(cfg, workspace)
    if not wss:
        raise KeyError(workspace or "")
    if len(wss) > 1:
        raise ValueError("several workspaces: say which one with ?workspace=<id>")
    w = wss[0]
    issue = _run_gh(["issue", "view", str(number), "--json", VIEW_FIELDS], Path(w["path"]))
    return {"workspace": w["id"], "path": w["path"], "issue": issue}


RED = {"failure", "timed_out", "cancelled", "startup_failure", "action_required"}
_GH_URL = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def _git(args: list[str], cwd: Path) -> str | None:
    try:
        p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def github_slug(remote_url: str | None) -> str | None:
    """owner/name of a GitHub remote URL (https or ssh), else None."""
    m = _GH_URL.search((remote_url or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def ci_state(run: dict[str, Any] | None, head: str | None) -> str:
    """green | red | stale-red | pending | unknown — the same reading as the github_ci_status gate."""
    if not run:
        return "unknown"
    if run.get("status") != "completed":
        state = "pending"
    elif (run.get("conclusion") or "") in RED:
        state = "red"
    else:
        state = "green"
    if state == "red" and head and run.get("headSha") and run.get("headSha") != head:
        state = "stale-red"
    return state


def repo_status(cfg: Any, use_gh: bool = True) -> dict[str, Any]:
    """Per workspace: its GitHub repository, current branch and head, and the latest CI run on that branch."""
    gh = _gh() if use_gh else None
    out = []
    for w in _workspaces(cfg):
        path = Path(w["path"])
        e: dict[str, Any] = {**w, "repo": None, "url": None, "branch": None, "head": None, "default_branch": None, "ci": None, "error": None}
        out.append(e)
        if not path.is_dir():
            e["error"] = f"workspace folder not found: {w['path']}"
            continue
        if _git(["rev-parse", "--is-inside-work-tree"], path) != "true":
            e["error"] = "not a git repository"
            continue
        branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], path)
        e["branch"] = None if branch in (None, "HEAD") else branch
        e["head"] = _git(["rev-parse", "HEAD"], path)
        remote = _git(["remote", "get-url", "origin"], path)
        slug = github_slug(remote)
        if not slug:
            e["error"] = "no GitHub remote (origin)" if remote is None else f"origin is not on GitHub: {remote}"
            continue
        e["repo"] = slug
        e["url"] = f"https://github.com/{slug}"
        if not gh:
            continue
        try:
            info = _run_gh(["repo", "view", slug, "--json", "defaultBranchRef,url"], path) or {}
            e["default_branch"] = ((info.get("defaultBranchRef") or {}).get("name")) or None
            e["url"] = info.get("url") or e["url"]
            if e["branch"]:
                runs = _run_gh(["run", "list", "--branch", e["branch"], "--limit", "1", "--json",
                                "status,conclusion,headSha,workflowName,url,createdAt,displayTitle"], path) or []
                r = runs[0] if runs else None
                e["ci"] = {**(r or {}), "state": ci_state(r, e["head"]), "head_matches": bool(r) and r.get("headSha") == e["head"]}
        except GhError as exc:
            e["error"] = str(exc)
    return {"gh_installed": bool(_gh()), "workspaces": out}


def health(cfg: Any) -> dict[str, Any]:
    gh = _gh()
    authed: bool | None = None
    detail = ""
    if gh:
        try:
            p = subprocess.run([gh, "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=TIMEOUT_S, check=False)
            authed = p.returncode == 0
            detail = "" if authed else (p.stderr or p.stdout).strip()[-300:]
        except (OSError, subprocess.TimeoutExpired) as exc:
            authed, detail = False, str(exc)
    return {"ok": True, "gh_installed": bool(gh), "gh_authenticated": authed, "detail": detail, "workspaces": _workspaces(cfg)}


def register(ctx: Any) -> None:
    from fastapi import APIRouter, HTTPException, Query  # noqa: PLC0415

    r = APIRouter()

    @r.get("/health")
    def _health() -> dict[str, Any]:
        return health(ctx.config)

    @r.get("/issues")
    def _issues(workspace: str | None = None, state: str = "open", limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        try:
            return {"state": state, "workspaces": list_issues(ctx.config, workspace, state, limit)}
        except KeyError as exc:
            raise HTTPException(404, f"no workspace {exc.args[0]!r}") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.get("/issues/{number}")
    def _issue(number: int, workspace: str | None = None) -> dict[str, Any]:
        try:
            return get_issue(ctx.config, number, workspace)
        except KeyError as exc:
            raise HTTPException(404, f"no workspace {exc.args[0]!r}") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except GhError as exc:
            raise HTTPException(502, str(exc)) from exc

    @r.get("/repo")
    def _repo() -> dict[str, Any]:
        h = health(ctx.config)
        data = repo_status(ctx.config, use_gh=bool(h["gh_authenticated"]))
        return {**data, "gh_authenticated": h["gh_authenticated"], "detail": h["detail"]}

    ctx.add_router(r)

    def status_setup(p: Any) -> None:
        p.add_argument("--json", action="store_true", help="print JSON")

    def status_run(args: Any) -> int:
        data = repo_status(ctx.config)
        if args.json:
            print(json.dumps(data, indent=2))
            return 0
        if not data["gh_installed"]:
            print("gh (GitHub CLI) is not installed: CI status unknown")
        for w in data["workspaces"]:
            ci = w.get("ci") or {}
            line = f"{w['id']}: {w.get('repo') or '-'} @ {w.get('branch') or '-'}"
            if ci:
                line += f"  CI {ci.get('state')} ({ci.get('workflowName') or '?'}{', ' + ci['url'] if ci.get('url') else ''})"
            if w.get("error"):
                line += f"  [{w['error']}]"
            print(line)
        return 0

    ctx.add_command("github-status", "each workspace's GitHub repository, branch and CI status of its head", status_setup, status_run)

    def setup(p: Any) -> None:
        p.add_argument("--workspace", "-w", default=None, help="workspace id (default: every workspace)")
        p.add_argument("--state", default="open", choices=list(STATES))
        p.add_argument("--limit", type=int, default=50)
        p.add_argument("--number", "-n", type=int, default=None, help="show one issue with its body and comments")
        p.add_argument("--json", action="store_true", help="print JSON")

    def run(args: Any) -> int:
        cfg = ctx.config
        try:
            if args.number is not None:
                data = get_issue(cfg, args.number, args.workspace)
                if args.json:
                    print(json.dumps(data, indent=2))
                else:
                    i = data["issue"] or {}
                    labels = ", ".join(lb.get("name", "") for lb in i.get("labels") or [])
                    print(f"[{data['workspace']}] #{i.get('number')} {i.get('title')}  ({i.get('state')}{', ' + labels if labels else ''})")
                    print(i.get("url", ""))
                    print()
                    print(i.get("body") or "(no description)")
                    for c in i.get("comments") or []:
                        print(f"\n--- {(c.get('author') or {}).get('login', '?')} {c.get('createdAt', '')}\n{c.get('body', '')}")
                return 0
            data = list_issues(cfg, args.workspace, args.state, args.limit)
        except KeyError as exc:
            print(f"no workspace {exc.args[0]!r}; known: {', '.join(w['id'] for w in _workspaces(cfg)) or 'none'}")
            return 2
        except (ValueError, GhError) as exc:
            print(f"error: {exc}")
            return 1
        if args.json:
            print(json.dumps({"state": args.state, "workspaces": data}, indent=2))
            return 0
        if not data:
            print("this factory has no workspaces")
            return 0
        failed = 0
        for w in data:
            print(f"== {w['id']}  ({w['path']})")
            if w["error"]:
                failed += 1
                print(f"   error: {w['error']}")
            elif not w["issues"]:
                print(f"   no {args.state} issues")
            for i in w["issues"]:
                labels = ", ".join(lb.get("name", "") for lb in i.get("labels") or [])
                print(f"   #{i.get('number'):<6} {i.get('title')}" + (f"  [{labels}]" if labels else ""))
        return 1 if failed and failed == len(data) else 0

    ctx.add_command("issues", "GitHub issues of the factory's workspaces (through the gh CLI)", setup, run)
