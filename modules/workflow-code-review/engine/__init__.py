"""Code review: findings of a review, past reviews and open pull requests, for the studio and agents.

GET /api/m/workflow-code-review/runs/{run_id}/findings[?format=markdown]
GET /api/m/workflow-code-review/reviews
GET /api/m/workflow-code-review/pulls
GET /api/m/workflow-code-review/refs

CLI: factory findings <run-id> [--json | --markdown]; factory reviews [--json]
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from . import core


def register(ctx) -> None:
    r = APIRouter()

    @r.get("/runs/{run_id}/findings")
    def run_findings(run_id: str, format: str = "json") -> dict[str, Any]:  # noqa: A002
        data = core.findings(run_id)
        if data is None:
            raise HTTPException(404, f"run {run_id} not found")
        if format == "markdown":
            return {"run_id": run_id, "exists": data["exists"], "markdown": core.markdown(data) if data["exists"] else ""}
        return data

    @r.get("/reviews")
    def list_reviews(limit: int = 20) -> dict[str, Any]:
        return {"items": core.reviews(limit)}

    @r.get("/refs")
    def list_refs() -> dict[str, Any]:
        """Local branches of each workspace repository (the factory's own work branches left out)."""
        return {"repos": core.refs()}

    @r.get("/pulls")
    def list_pulls() -> dict[str, Any]:
        return core.pulls()

    ctx.add_router(r)

    def f_setup(p) -> None:
        p.add_argument("run_id")
        g = p.add_mutually_exclusive_group()
        g.add_argument("--json", action="store_true", help="print the normalised findings as JSON")
        g.add_argument("--markdown", action="store_true", help="print the review as Markdown (the default)")

    def f_run(args) -> int:
        data = core.findings(args.run_id)
        if data is None:
            print(f"error: run {args.run_id} not found")
            return 1
        if args.json:
            print(json.dumps(data, indent=1))
            return 0
        if not data["exists"]:
            print("This run has no findings.json (yet).")
            return 1
        print(core.markdown(data), end="")
        return 0

    ctx.add_command("findings", "show a code review's findings (Markdown, or --json)", setup=f_setup, run=f_run)

    def r_setup(p) -> None:
        p.add_argument("--json", action="store_true")
        p.add_argument("--limit", type=int, default=20)

    def r_run(args) -> int:
        items = core.reviews(args.limit)
        if args.json:
            print(json.dumps({"items": items}, indent=1))
            return 0
        if not items:
            print("No code reviews yet.")
        for it in items:
            c = it.get("counts") or {}
            counts = ", ".join(f"{c.get(s, 0)} {s}" for s in core.SEVERITIES) if c else "no findings yet"
            print(f"{it['run_id']}  {it['status']}  {core.VERDICT_LABEL.get(it.get('verdict') or '', '-')}  {it['title']}  ({counts})")
        return 0

    ctx.add_command("reviews", "list recent code reviews with their verdict and finding counts", setup=r_setup, run=r_run)
