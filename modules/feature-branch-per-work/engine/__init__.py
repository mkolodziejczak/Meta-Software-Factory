"""Branch per work: the API and CLI for every run's work branch (merge, pull request, discard).

GET  /api/m/feature-branch-per-work/branches            every run with a work branch, waiting first
GET  /api/m/feature-branch-per-work/runs/{run_id}        one run's branch(es), commits and files
POST /api/m/feature-branch-per-work/runs/{run_id}/merge  {message?}
POST /api/m/feature-branch-per-work/runs/{run_id}/pr     {title?, body?}
POST /api/m/feature-branch-per-work/runs/{run_id}/discard
POST /api/m/feature-branch-per-work/cleanup              remove worktrees of merged/discarded/empty work

CLI: factory branches [--json] [--waiting]; factory branch merge|pr|discard <run-id>; factory branch cleanup
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import core

MODULE = "feature-branch-per-work"


class MergeBody(BaseModel):
    message: str | None = None


class PrBody(BaseModel):
    title: str | None = None
    body: str | None = None


def _print_results(res: dict[str, Any]) -> None:
    for r in res.get("results", []):
        line = f"{r['repo']}: {r['result']}"
        if r.get("url"):
            line += f" {r['url']}"
        print(line)
        if r.get("detail"):
            print("  " + str(r["detail"]).strip().replace("\n", "\n  "))


def _print_list(items: list[dict[str, Any]]) -> None:
    if not items:
        print("No work has run on its own branch yet.")
        return
    for b in items:
        t = b.get("totals") or {}
        print(f"{b['run_id']}  {b['state_label']}  {b['title']}")
        for r in b.get("repos", []):
            flags = [f"{r['commits']} commit(s)", f"{len(r['files'])} file(s)"]
            if r["merged"]:
                flags.append(f"merged into {r['current_branch']}")
            if r["uncommitted"]:
                flags.append("uncommitted changes")
            if not r["worktree_exists"]:
                flags.append("no worktree")
            if r["original_dirty"]:
                flags.append("your checkout has uncommitted changes")
            print(f"    {r['branch']} (from {r['base_branch']} {r['base'][:8]} in {r['repo']}): {', '.join(flags)}")
        if b.get("error"):
            print(f"    error: {b['error']}")
        if not b.get("repos") and t:
            print("    (no repositories)")


def register(ctx) -> None:
    r = APIRouter()

    def guard(fn, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except core.ActionError as exc:
            raise HTTPException(exc.status, exc.message) from exc

    @r.get("/branches")
    def branches(waiting: bool = False) -> dict[str, Any]:
        items = core.all_branches(ctx.data_dir)
        counts = core.summary(items)
        if waiting:
            items = [b for b in items if b["waiting"]]
        return {"items": items, "counts": counts}

    @r.get("/runs/{run_id}")
    def run_branch(run_id: str) -> dict[str, Any]:
        d = guard(core.run_dir, run_id)
        return {"isolated": (item := core.describe(d, ctx.data_dir)) is not None, "branch": item}

    @r.post("/runs/{run_id}/merge")
    def merge(run_id: str, body: MergeBody | None = None) -> dict[str, Any]:
        return guard(core.merge, run_id, ctx.data_dir, (body.message if body else None))

    @r.post("/runs/{run_id}/pr")
    def pr(run_id: str, body: PrBody | None = None) -> dict[str, Any]:
        return guard(core.open_pr, run_id, ctx.data_dir, body.title if body else None, body.body if body else None)

    @r.post("/runs/{run_id}/discard")
    def discard(run_id: str) -> dict[str, Any]:
        return guard(core.discard, run_id, ctx.data_dir)

    @r.post("/cleanup")
    def cleanup() -> dict[str, Any]:
        return core.cleanup(ctx.data_dir)

    ctx.add_router(r)

    # --- CLI (agentic parity) -------------------------------------------------
    def list_setup(p) -> None:
        p.add_argument("--json", action="store_true", help="print JSON")
        p.add_argument("--waiting", action="store_true", help="only finished work waiting for a decision")

    def list_run(args) -> int:
        items = core.all_branches(ctx.data_dir)
        if args.waiting:
            items = [b for b in items if b["waiting"]]
        if args.json:
            print(json.dumps({"items": items, "counts": core.summary(items)}, indent=1))
        else:
            _print_list(items)
        return 0

    ctx.add_command("branches", "list every run's work branch and its state (waiting for a decision first)", setup=list_setup, run=list_run)

    def act_setup(p) -> None:
        p.add_argument("action", choices=["merge", "pr", "discard", "cleanup"],
                       help="merge into your checkout's branch | push and open a pull request | delete branch and worktree | remove worktrees of merged/discarded/empty work")
        p.add_argument("run_id", nargs="?", help="the work's run id (not for cleanup)")
        p.add_argument("--message", help="merge commit message (merge)")
        p.add_argument("--title", help="pull request title (pr)")
        p.add_argument("--body", help="pull request body (pr)")
        p.add_argument("--json", action="store_true", help="print JSON")

    def act_run(args) -> int:
        try:
            if args.action == "cleanup":
                res = core.cleanup(ctx.data_dir)
                if args.json:
                    print(json.dumps(res, indent=1))
                else:
                    print("\n".join(f"cleaned up {x['run_id']} ({x['state']}): {x['title']}" for x in res["removed"]) or "Nothing to clean up.")
                return 0
            if not args.run_id:
                print("error: give the run id of the work")
                return 2
            if args.action == "merge":
                res = core.merge(args.run_id, ctx.data_dir, args.message)
            elif args.action == "pr":
                res = core.open_pr(args.run_id, ctx.data_dir, args.title, args.body)
            else:
                res = core.discard(args.run_id, ctx.data_dir)
        except core.ActionError as exc:
            print(f"error: {exc.message}")
            return 1
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            _print_results(res)
        return 0 if res.get("ok") else 1

    ctx.add_command("branch", "decide on a run's work branch: merge, pr, discard <run-id>; or cleanup", setup=act_setup, run=act_run)
