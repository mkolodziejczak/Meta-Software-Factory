"""A run's own branch: status, merge, pull request, discard (/api/v/runs/<id>/branch...)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from swarm import branches

router = APIRouter()


def _run_dir(run_id: str) -> Path:
    from server import app as app_mod  # noqa: PLC0415

    d = Path(app_mod.RUNS_DIR) / run_id
    if not (d / "run_state.json").exists():
        raise HTTPException(404, f"run {run_id} not found")
    return d


def _title(d: Path) -> str:
    st = json.loads((d / "run_state.json").read_text(encoding="utf-8"))
    return st.get("title") or str((st.get("inputs") or {}).get("task") or st["run_id"])[:80]


def _active(d: Path) -> bool:
    st = json.loads((d / "run_state.json").read_text(encoding="utf-8"))
    return st.get("status") in ("running", "pending", "paused", "waiting_rate_limit")


@router.get("/runs/{run_id}/branch")
def branch_status(run_id: str) -> dict[str, Any]:
    d = _run_dir(run_id)
    st = branches.status(d)
    return {"isolated": st is not None, **(st or {})}


class MergeBody(BaseModel):
    message: str | None = None


@router.post("/runs/{run_id}/branch/merge")
def branch_merge(run_id: str, body: MergeBody) -> dict[str, Any]:
    d = _run_dir(run_id)
    if _active(d):
        raise HTTPException(409, "the work is still running; merge when it has finished")
    if branches.load(d) is None:
        raise HTTPException(404, "this work did not run on its own branch")
    branches.commit_all(d, f"factory: {_title(d)}")
    res = branches.merge(d, message=body.message or f"Merge work: {_title(d)} ({run_id})")
    return {"results": res, **(branches.status(d) or {})}


class PrBody(BaseModel):
    title: str | None = None
    body: str | None = None


@router.post("/runs/{run_id}/branch/pr")
def branch_pr(run_id: str, body: PrBody) -> dict[str, Any]:
    d = _run_dir(run_id)
    if _active(d):
        raise HTTPException(409, "the work is still running; open the pull request when it has finished")
    if branches.load(d) is None:
        raise HTTPException(404, "this work did not run on its own branch")
    branches.commit_all(d, f"factory: {_title(d)}")
    text = body.body
    if not text:
        from server.views import _final_note  # noqa: PLC0415

        text = _final_note(json.loads((d / "run_state.json").read_text(encoding="utf-8"))) or _title(d)
    res = branches.open_pr(d, title=body.title or _title(d), body=text[:60000])
    return {"results": res, **(branches.status(d) or {})}


@router.post("/runs/{run_id}/branch/discard")
def branch_discard(run_id: str) -> dict[str, Any]:
    d = _run_dir(run_id)
    if _active(d):
        raise HTTPException(409, "the work is still running; cancel it first")
    if branches.load(d) is None:
        raise HTTPException(404, "this work did not run on its own branch")
    return {"results": branches.discard(d)}
