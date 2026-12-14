"""Branch per work: every run's work branch, its state, and the person's decisions.

Built on the kernel's ``swarm.branches`` (prepare/save/status/commit_all/merge/open_pr/discard).
Everything here reads the run folders, so the API, the CLI and the studio see the same thing.
Decisions (merged, pull request opened, discarded, cleaned up) are kept in the module's data
folder: git alone cannot tell "pull request opened" from "waiting".
"""

from __future__ import annotations

import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ACTIVE = ("running", "pending", "paused", "waiting_rate_limit")
# The order of the Branches list: what needs the person first.
ORDER = {"waiting": 0, "running": 1, "pr_open": 2, "empty": 3, "merged": 4, "discarded": 5}
LABEL = {
    "waiting": "Waiting for your decision", "running": "Work in progress", "pr_open": "Pull request opened",
    "empty": "No changes", "merged": "Merged", "discarded": "Discarded",
}
_lock = threading.Lock()


class ActionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def runs_root() -> Path:
    from swarm import insights  # noqa: PLC0415

    return insights.runs_root()


def _git(repo: Path, *args: str) -> str:
    from swarm import branches  # noqa: PLC0415

    return branches._git(repo, *args, check=False).stdout  # noqa: SLF001


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------


def _decisions_file(data_dir: Path) -> Path:
    return Path(data_dir) / "decisions.json"


def decisions(data_dir: Path) -> dict[str, dict[str, Any]]:
    f = _decisions_file(data_dir)
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except ValueError:
        return {}


def _record(data_dir: Path, run_id: str, **entry: Any) -> None:
    with _lock:
        d = decisions(data_dir)
        cur = d.get(run_id) or {}
        cur.update({k: v for k, v in entry.items() if v is not None}, at=_now())
        d[run_id] = cur
        f = _decisions_file(data_dir)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def run_dir(run_id: str) -> Path:
    if not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        raise ActionError(404, f"run {run_id!r} not found")
    d = runs_root() / run_id
    if not (d / "run_state.json").exists():
        raise ActionError(404, f"run {run_id} not found")
    return d


def _state(d: Path) -> dict[str, Any]:
    try:
        return json.loads((d / "run_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def title_of(st: dict[str, Any]) -> str:
    task = (st.get("inputs") or {}).get("task")
    if isinstance(task, list):
        task = ", ".join(str(t) for t in task)
    first = next((ln.strip() for ln in str(task or "").splitlines() if ln.strip()), "")
    return (st.get("title") or first or st.get("run_id") or "")[:120]


def _commits(repo: Path, base: str, branch: str, limit: int = 50) -> list[dict[str, str]]:
    out = _git(repo, "log", f"--max-count={limit}", "--format=%H%x1f%s%x1f%an%x1f%aI", f"{base}..{branch}")
    rows = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            rows.append({"sha": parts[0], "subject": parts[1], "author": parts[2], "at": parts[3]})
    return rows


def _shortstat(repo: Path, base: str, branch: str) -> dict[str, int]:
    adds = dels = 0
    for line in _git(repo, "diff", "--numstat", f"{base}...{branch}").splitlines():
        a, _, rest = line.partition("\t")
        d, _, _ = rest.partition("\t")
        adds += int(a) if a.isdigit() else 0
        dels += int(d) if d.isdigit() else 0
    return {"additions": adds, "deletions": dels}


def describe(d: Path, data_dir: Path, *, decided: dict[str, dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """A run's work branch(es) with everything a person needs to decide; None without a branch."""
    from swarm import branches  # noqa: PLC0415

    data = branches.load(d)
    if not data:
        return None
    st = _state(d)
    run_id = st.get("run_id") or d.name
    decision = (decided if decided is not None else decisions(data_dir)).get(run_id) or {}
    final = decision.get("final")
    if final and (st.get("status") or "") not in ACTIVE:
        # Settled for good (discarded, or cleaned up after a merge or with no changes): nothing left in git to ask.
        return {**final, "decision": {k: v for k, v in decision.items() if k != "final"}}
    raw = branches.status(d) or {"repos": []}
    repos = []
    for r in raw["repos"]:
        repo = Path(r["repo"])
        exists = r["branch_exists"]
        remotes = _git(repo, "remote").split() if repo.exists() else []
        commits = _commits(repo, r["base"], r["branch"]) if exists else []
        repos.append({
            "repo": r["repo"], "name": repo.name, "worktree": r["worktree"], "branch": r["branch"],
            "base": r["base"], "base_branch": r["base_branch"],
            "current_branch": _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() if repo.exists() else "",
            "branch_exists": exists, "worktree_exists": r["worktree_exists"],
            "commits": r["commits"], "commit_list": commits, "files": r["files"],
            **(_shortstat(repo, r["base"], r["branch"]) if exists else {"additions": 0, "deletions": 0}),
            "merged": r["merged"], "uncommitted": r["uncommitted"],
            "original_dirty": r["original_dirty_now"], "original_was_dirty": bool(r.get("original_was_dirty")),
            "has_origin": "origin" in remotes, "has_remote": bool(remotes),
        })
    status = st.get("status") or "unknown"
    active = status in ACTIVE
    changed = [r for r in repos if r["branch_exists"] and (r["commits"] or r["uncommitted"])]
    if active:
        state = "running"
    elif decision.get("empty") and not any(r["branch_exists"] for r in repos):
        state = "empty"
    elif decision.get("action") == "discarded" or not any(r["branch_exists"] or r["worktree_exists"] for r in repos):
        state = "discarded"
    elif changed and all(r["merged"] and not r["uncommitted"] for r in changed):
        state = "merged"
    elif not changed:
        state = "merged" if decision.get("action") == "merged" else "empty"
    elif decision.get("action") == "pr":
        state = "pr_open"
    else:
        state = "waiting"
    return {
        "run_id": run_id, "title": title_of(st), "status": status, "process_id": st.get("process_id"),
        "team_id": st.get("team_id"), "created_at": st.get("created_at"), "finished_at": st.get("finished_at"),
        "workspace": data.get("workspace"), "original": data.get("original"),
        "state": state, "state_label": LABEL[state], "waiting": state == "waiting",
        "decision": {k: v for k, v in decision.items() if k != "final"} or None, "repos": repos,
        "totals": {
            "commits": sum(r["commits"] for r in repos), "files": sum(len(r["files"]) for r in repos),
            "additions": sum(r["additions"] for r in repos), "deletions": sum(r["deletions"] for r in repos),
            "uncommitted": any(r["uncommitted"] for r in repos),
            "worktrees": sum(1 for r in repos if r["worktree_exists"]),
        },
        "can_merge": state in ("waiting", "pr_open") and not any(r["original_dirty"] for r in changed),
        "can_pr": state == "waiting" and all(r["has_origin"] for r in changed),
        "can_discard": state not in ("running", "discarded"),
        "gh": bool(shutil.which("gh")),
    }


def all_branches(data_dir: Path) -> list[dict[str, Any]]:
    """Every run with a work branch, what waits for a decision first, then newest first."""
    root = runs_root()
    if not root.is_dir():
        return []
    decided = decisions(data_dir)
    dirs = [d for d in root.iterdir() if (d / "branches.json").is_file() and (d / "run_state.json").is_file()]

    def one(d: Path) -> dict[str, Any] | None:
        try:
            return describe(d, data_dir, decided=decided)
        except Exception as exc:  # noqa: BLE001 — one broken run must not hide the others
            return {"run_id": d.name, "title": d.name, "status": "unknown", "state": "waiting", "state_label": "Could not be read",
                    "waiting": False, "error": str(exc), "repos": [], "totals": {}, "decision": None}

    # git is a process per question: ask for several runs at once.
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(dirs)))) as pool:
        out = [item for item in pool.map(one, dirs) if item]
    out.sort(key=lambda b: b.get("finished_at") or b.get("created_at") or "", reverse=True)
    out.sort(key=lambda b: ORDER.get(b["state"], 9))
    return out


def summary(items: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for b in items:
        counts[b["state"]] = counts.get(b["state"], 0) + 1
    return counts


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


def _for_action(run_id: str, verb: str) -> Path:
    from swarm import branches  # noqa: PLC0415

    d = run_dir(run_id)
    if branches.load(d) is None:
        raise ActionError(404, "this work did not run on its own branch")
    if (_state(d).get("status") or "") in ACTIVE:
        raise ActionError(409, f"the work is still running; {verb} when it has finished")
    return d


def merge(run_id: str, data_dir: Path, message: str | None = None) -> dict[str, Any]:
    from swarm import branches  # noqa: PLC0415

    d = _for_action(run_id, "merge")
    title = title_of(_state(d))
    branches.commit_all(d, f"factory: {title}")
    results = branches.merge(d, message=message or f"Merge work: {title} ({run_id})")
    if any(r["result"] in ("merged", "already merged") for r in results):
        _record(data_dir, run_id, action="merged")
    return {"results": results, "ok": all(r["result"] in ("merged", "already merged", "nothing to merge") for r in results),
            "branch": describe(d, data_dir)}


def open_pr(run_id: str, data_dir: Path, title: str | None = None, body: str | None = None) -> dict[str, Any]:
    from swarm import branches  # noqa: PLC0415

    d = _for_action(run_id, "open the pull request")
    st = _state(d)
    name = title_of(st)
    branches.commit_all(d, f"factory: {name}")
    text = body
    if not text:
        try:
            from server.views import _final_note  # noqa: PLC0415

            text = _final_note(st)
        except Exception:  # noqa: BLE001 — outside the server: the title is the body
            text = None
        text = text or f"{name}\n\nWork {run_id} of the software factory."
    results = branches.open_pr(d, title=title or name, body=text[:60000])
    urls = [r.get("url") for r in results if r.get("url")]
    pushed = [r for r in results if r["result"].startswith(("pull request opened", "pushed"))]
    if pushed:
        _record(data_dir, run_id, action="pr", urls=urls or None)
    return {"results": results, "ok": bool(pushed) and all(r["result"] == "pull request opened" for r in pushed), "urls": urls,
            "branch": describe(d, data_dir)}


def discard(run_id: str, data_dir: Path) -> dict[str, Any]:
    from swarm import branches  # noqa: PLC0415

    d = _for_action(run_id, "discard it")
    before = describe(d, data_dir)
    results = branches.discard(d)
    final = _settled(before, "discarded") if before else None
    _record(data_dir, run_id, action="discarded", final=final)
    return {"results": results, "ok": True, "branch": describe(d, data_dir)}


def _settled(item: dict[str, Any], state: str) -> dict[str, Any]:
    """What a run's branch looked like when it was settled, kept so the list needs no git for it."""
    out = {k: v for k, v in item.items() if k != "decision"}
    gone = state in ("discarded", "empty")  # an empty branch is deleted by the clean-up
    out["repos"] = [{**r, "worktree_exists": False, "branch_exists": r["branch_exists"] and not gone, "uncommitted": False,
                     "original_dirty": False} for r in item["repos"]]
    out.update(state=state, state_label=LABEL[state], waiting=False, can_merge=False, can_pr=False, can_discard=False,
               totals={**item["totals"], "worktrees": 0, "uncommitted": False})
    return out


def cleanup(data_dir: Path) -> dict[str, Any]:
    """Remove the worktrees of merged, discarded and empty work (an empty branch goes too: it holds
    nothing). Merged branches stay in git; work waiting for a decision is never touched."""
    from swarm import branches  # noqa: PLC0415

    removed = []
    for b in all_branches(data_dir):
        if b["state"] not in ("merged", "discarded", "empty"):
            continue
        d = runs_root() / b["run_id"]
        data = branches.load(d) or {}
        did = False
        for r in b["repos"]:
            repo = Path(r["repo"])
            if r["worktree_exists"]:
                _git(repo, "worktree", "remove", "--force", r["worktree"])
                did = True
            _git(repo, "worktree", "prune")
            if b["state"] == "empty" and r["branch_exists"] and not r["commits"]:
                _git(repo, "branch", "-D", r["branch"])
                did = True
        ws = data.get("workspace")
        if ws and Path(ws).exists():
            shutil.rmtree(ws, ignore_errors=True)
            did = True
        if did:
            removed.append({"run_id": b["run_id"], "title": b["title"], "state": b["state"]})
            _record(data_dir, b["run_id"], cleaned=True, final=_settled(b, b["state"]), **({"empty": True} if b["state"] == "empty" else {}))
    return {"removed": removed}
