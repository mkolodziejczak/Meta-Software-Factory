"""The factory app's own API (/api/v/...): purpose-built for its screens.

Home, Work, a run as a piece of software work (steps, checks, code changes, report), Activity,
Quality, Spend, Schedules, Project knowledge, Workflows and the factory's configuration. The
generic run/team/process endpoints in app.py stay for editing and for agents.
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from swarm import changes as changes_mod
from swarm import factory as factory_mod
from swarm import insights

router = APIRouter(prefix="/api/v")

ACTIVE = ("running", "pending", "paused", "waiting_rate_limit")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.md$")


def _app():
    from server import app as app_mod  # noqa: PLC0415 — the router lives inside the app

    return app_mod


def _tz():
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        return ZoneInfo(_app().settings.timezone)
    except Exception:  # noqa: BLE001
        return timezone.utc


def _root() -> Path:
    return Path(_app().RUNS_DIR)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _since(period: str) -> datetime:
    m = re.fullmatch(r"(\d+)([dw])", period or "7d")
    if not m:
        raise HTTPException(422, "period is like 7d, 30d or 12w")
    n = int(m.group(1)) * (7 if m.group(2) == "w" else 1)
    local = _now().astimezone(_tz()).replace(hour=0, minute=0, second=0, microsecond=0)
    return (local - timedelta(days=n - 1)).astimezone(timezone.utc)


def _duration(st: dict[str, Any]) -> float | None:
    a, b = insights.parse_ts(st.get("started_at")), insights.parse_ts(st.get("finished_at"))
    if a and b:
        return (b - a).total_seconds()
    if a and st.get("status") in ACTIVE:
        return (_now() - a).total_seconds()
    return None


def _final_note(st: dict[str, Any]) -> str | None:
    """The run's hand-off: the last summary artifact written (the report step's note)."""
    arts = st.get("artifacts") or {}
    cands = [p for k, p in arts.items() if (k.startswith("handoff_") or k in ("final_report", "handoff_final")) and p]
    if not cands:
        return None
    paths = [Path(p) for p in cands if Path(p).exists()]
    if not paths:
        return None
    best = max(paths, key=lambda p: p.stat().st_mtime)
    if any(k == "final_report" for k in arts):
        fr = Path(arts["final_report"])
        if fr.exists():
            best = fr
    try:
        return best.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _excerpt(md: str | None, n: int = 260) -> str:
    if not md:
        return ""
    lines = [ln.strip() for ln in md.splitlines() if ln.strip() and not ln.strip().startswith(("#", "---", "|", "```"))]
    text = " ".join(lines)
    # Plain text for a one-paragraph preview: no Markdown emphasis, code ticks or link syntax.
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(\*\*|__|\*|`)", "", text)
    return text[:n] + ("…" if len(text) > n else "")


_change_cache: dict[str, tuple[str, dict[str, Any]]] = {}


def _changes_summary(st: dict[str, Any]) -> dict[str, Any] | None:
    """Files/lines changed; cached for finished runs (a git call per repository)."""
    key = st["run_id"]
    marker = f"{st.get('status')}:{st.get('finished_at')}"
    hit = _change_cache.get(key)
    if hit and hit[0] == marker and st.get("status") not in ACTIVE:
        return hit[1]
    if not (Path(st["run_dir"]) / changes_mod.BASE_FILE).exists():
        return None
    try:
        s = changes_mod.summary(st["run_dir"])
    except Exception:  # noqa: BLE001
        return None
    _change_cache[key] = (marker, s)
    return s


_names: dict[str, str] = {}


def _pipeline_name(harness_id: str | None) -> str | None:
    if not harness_id or "__" in harness_id:
        return None
    if harness_id not in _names:
        try:
            _names[harness_id] = _app().library.get(harness_id).spec.name
        except Exception:  # noqa: BLE001
            _names[harness_id] = ""
    return _names[harness_id] or None


def _work_item(st: dict[str, Any], *, with_changes: bool = False) -> dict[str, Any]:
    inputs = st.get("inputs") or {}
    task = inputs.get("task")
    if isinstance(task, list):
        task = ", ".join(str(t) for t in task)
    item = {
        "run_id": st["run_id"], "title": st.get("title") or (str(task or "")[:90]) or _pipeline_name(st.get("harness_id")) or st["run_id"], "status": st.get("status"),
        "workflow": insights.workflow_of(st), "team_id": st.get("team_id"), "process_id": st.get("process_id"), "harness_id": st.get("harness_id"),
        "created_at": st.get("created_at"), "started_at": st.get("started_at"), "finished_at": st.get("finished_at"), "duration_s": _duration(st),
        "cost_usd": st.get("total_cost_usd", 0), "tokens": (st.get("total_input_tokens") or 0) + (st.get("total_output_tokens") or 0),
        "premium_requests": st.get("total_premium_requests", 0), "current_phase": st.get("current_phase"), "error": st.get("error"),
        "trigger": inputs.get("_trigger"), "recipe": inputs.get("_recipe"), "workspace": st.get("workspace"), "parent_run_id": st.get("parent_run_id"),
        "task": task,
    }
    if with_changes:
        item["changes"] = _changes_summary(st)
    return item


def _work_states() -> list[dict[str, Any]]:
    return [s for s in insights.iter_states(_root()) if not insights.is_chat(s) and not s.get("parent_run_id")]


# ---------------------------------------------------------------------------
# Home
# ---------------------------------------------------------------------------


@router.get("/home")
def home() -> dict[str, Any]:
    app = _app()
    states = _work_states()
    inbox = app.db.inbox(state="open", limit=100)
    questions = {f"q:{q['id']}": q for q in app.db.questions(limit=300)}
    needs = []
    for it in inbox:
        if it.get("kind") in ("question", "approval", "failed", "spend"):
            q = questions.get(it["key"])
            needs.append({**it, "question": q})
    running = [_work_item(s) for s in states if s.get("status") in ACTIVE][:8]
    finished = []
    for s in states:
        if s.get("status") in ("completed", "failed", "cancelled"):
            item = _work_item(s, with_changes=True)
            item["summary"] = _excerpt(_final_note(s))
            finished.append(item)
        if len(finished) >= 6:
            break
    week = insights.spend(_since("7d"), by="day", tz=_tz(), root=_root())
    return {
        "factory": {"name": factory_mod.config().name, "description": factory_mod.config().description},
        "needs_you": needs[:10], "running": running, "recent": finished,
        "health": project_health(), "spend": {"total": week["total"], "series": week["series"], "by_provider": week["by_provider"]},
        "upcoming": upcoming(days=7)[:6],
        "counts": {"runs_7d": sum(1 for s in states if (insights.parse_ts(s.get("created_at")) or _now()) >= _since("7d"))},
    }


def project_health() -> dict[str, Any]:
    """Per surface: its commands and how its latest build/test checks went."""
    root = factory_mod.root()
    status_file = root / "knowledge" / "build_status.json"
    configured = None
    cfg_file = root / "knowledge" / "configured.json"
    if cfg_file.exists():
        try:
            configured = json.loads(cfg_file.read_text(encoding="utf-8"))
        except ValueError:
            configured = None
    surfaces = []
    if status_file.exists():
        try:
            data = json.loads(status_file.read_text(encoding="utf-8"))
            surfaces = [{"repo": r.get("repo"), "cwd": r.get("cwd"), "ok": r.get("ok"), "notes": r.get("notes"),
                         "build": r.get("build_command"), "test": r.get("test_command"), "e2e": r.get("e2e_command"),
                         "smoke": r.get("smoke_command"), "kind": r.get("kind")} for r in data.get("repos", [])]
        except ValueError:
            pass
    latest: dict[str, dict[str, Any]] = {}
    for st in insights.iter_states(_root()):
        for c in insights.run_checks(st["run_dir"]):
            names = [n.strip().split(":")[0] for n in str(c.get("reason") or "").split("; ")]
            for n in names:
                if n in ("build_floor", "regression_floor", "smoke", "e2e_floor", "baseline") and n not in latest:
                    latest[n] = {"passed": c.get("passed"), "reason": c.get("reason"), "at": c.get("at"), "run_id": st["run_id"]}
        if len(latest) >= 4:
            break
    return {"configured": configured, "surfaces": surfaces, "latest_checks": latest}


# ---------------------------------------------------------------------------
# Work
# ---------------------------------------------------------------------------


@router.get("/work")
def work(status: str = "all", q: str = "", workflow: str = "", limit: int = 200) -> dict[str, Any]:
    items = []
    for s in _work_states():
        st = s.get("status")
        if status == "active" and st not in ACTIVE:
            continue
        if status == "done" and st != "completed":
            continue
        if status == "failed" and st not in ("failed", "cancelled"):
            continue
        item = _work_item(s)
        if workflow and item["workflow"] != workflow:
            continue
        if q and q.lower() not in f"{item['title']} {item['task'] or ''} {item['run_id']}".lower():
            continue
        items.append(item)
        if len(items) >= limit:
            break
    workflows = sorted({_work_item(s)["workflow"] for s in _work_states()})
    return {"items": items, "workflows": workflows}


@router.get("/runs/{run_id}")
def run_detail(run_id: str) -> dict[str, Any]:
    app = _app()
    run_dir = _root() / run_id
    sf = run_dir / "run_state.json"
    if not sf.exists():
        raise HTTPException(404, f"run {run_id} not found")
    st = json.loads(sf.read_text(encoding="utf-8"))
    spec = None
    try:
        spec = app._run_detail(run_id).get("spec")  # noqa: SLF001 — the compiled snapshot the engine runs against
    except Exception:  # noqa: BLE001
        spec = None
    if not spec or not spec.get("phases"):
        try:
            from swarm.registry import load_spec  # noqa: PLC0415

            spec = load_spec(run_dir / "harness.snapshot.yaml").model_dump(mode="json")
        except Exception:  # noqa: BLE001
            spec = spec or None
    ev = insights.run_events(run_dir)
    cost_roles: dict[str, dict[str, float]] = {}
    for c in ev.costs:
        r = cost_roles.setdefault(c["agent"] or "?", {"usd": 0.0, "tokens": 0, "sessions": 0, "provider": c["provider"]})
        r["usd"] += c["usd"]
        r["tokens"] += c["input_tokens"] + c["output_tokens"]
        r["sessions"] += 1
    qdir = run_dir / "questions"
    qs = []
    if qdir.is_dir():
        for f in sorted(qdir.glob("*.json")):
            try:
                qs.append(json.loads(f.read_text(encoding="utf-8")))
            except ValueError:
                pass
    children = [_work_item(s) for s in insights.iter_states(_root()) if s.get("parent_run_id") == run_id]
    notes = []
    for k, p in (st.get("artifacts") or {}).items():
        if k.startswith("handoff_") and p and Path(p).exists():
            notes.append({"id": k, "path": p, "step": k.removeprefix("handoff_"), "at": datetime.fromtimestamp(Path(p).stat().st_mtime, timezone.utc).isoformat()})
    notes.sort(key=lambda n: n["at"])
    return {
        "item": _work_item(st, with_changes=True), "state": st, "spec": spec, "steps": insights.run_steps(st, spec),
        "report": _final_note(st), "questions": qs, "cost_by_role": cost_roles, "children": children, "notes": notes,
        "artifacts": st.get("artifacts") or {},
    }


@router.get("/runs/{run_id}/changes")
def run_changes(run_id: str) -> dict[str, Any]:
    run_dir = _root() / run_id
    if not run_dir.exists():
        raise HTTPException(404, f"run {run_id} not found")
    repos = changes_mod.changes(run_dir)
    return {"tracked": (run_dir / changes_mod.BASE_FILE).exists(), "repos": [
        {"repo": r.repo, "name": r.name, "base": r.base, "head_now": r.head_now, "commits": r.commits, "truncated": r.truncated, "error": r.error,
         "files": [f.__dict__ for f in r.files], "diff": r.diff} for r in repos]}


@router.get("/runs/{run_id}/checks")
def run_checks(run_id: str) -> list[dict[str, Any]]:
    run_dir = _root() / run_id
    if not run_dir.exists():
        raise HTTPException(404, f"run {run_id} not found")
    return insights.run_checks(run_dir)


@router.get("/runs/{run_id}/note")
def run_note(run_id: str, artifact: str) -> dict[str, Any]:
    run_dir = _root() / run_id
    st = json.loads((run_dir / "run_state.json").read_text(encoding="utf-8"))
    p = (st.get("artifacts") or {}).get(artifact)
    if not p or not Path(p).exists():
        raise HTTPException(404, "no such note")
    return {"artifact": artifact, "content": Path(p).read_text(encoding="utf-8", errors="replace")}


# ---------------------------------------------------------------------------
# Activity, quality, spend
# ---------------------------------------------------------------------------


@router.get("/activity")
def activity() -> dict[str, Any]:
    act = insights.activity(_root())
    summaries_dir = factory_mod.root() / "runs" / "modules" / "ux-tool-summaries"
    for r in act["live"]:
        f = summaries_dir / f"{r['run_id']}.jsonl"
        if f.exists():
            try:
                lines = f.read_text(encoding="utf-8").splitlines()[-10:]
                r["summaries"] = [json.loads(x) for x in lines if x.strip()]
            except (OSError, ValueError):
                r["summaries"] = []
    app = _app()
    snap = app.scheduler.snapshot()
    return {**act, "scheduler": snap}


@router.get("/quality")
def quality(period: str = "30d") -> dict[str, Any]:
    return insights.quality(_since(period), tz=_tz(), root=_root())


@router.get("/spend")
def spend(period: str = "30d", by: str = "day") -> dict[str, Any]:
    if by not in ("day", "week", "month"):
        raise HTTPException(422, "by is day, week or month")
    out = insights.spend(_since(period), by=by, tz=_tz(), root=_root())
    s = _app().settings
    from swarm import budget  # noqa: PLC0415

    day_start, week_start = budget.period_starts(s.timezone)
    out["budgets"] = {
        "run_usd": s.budget_run_usd, "day_usd": s.budget_day_usd, "week_usd": s.budget_week_usd, "action": s.budget_action,
        "today_usd": insights.period_spend_usd(day_start, _root()), "this_week_usd": insights.period_spend_usd(week_start, _root()),
    }
    return out


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


def upcoming(days: int = 14) -> list[dict[str, Any]]:
    app = _app()
    from swarm import schedule as schedule_mod  # noqa: PLC0415

    if not factory_mod.has("schedules"):
        return []
    out = []
    horizon = _now() + timedelta(days=days)
    for r in app.recipes_lib.list():
        if not r.schedule.strip() or not r.schedule_enabled or not schedule_mod.valid(r.schedule):
            continue
        at = _now()
        for _ in range(60):
            nxt = schedule_mod.next_fire(r.schedule, at, app.settings.timezone)
            if nxt is None or nxt > horizon:
                break
            out.append({"recipe": r.id, "name": r.name, "icon": r.icon, "at": nxt.isoformat(), "describe": schedule_mod.describe(r.schedule)})
            at = nxt + timedelta(seconds=1)
    out.sort(key=lambda x: x["at"])
    return out


@router.get("/schedules")
def schedules(days: int = 14) -> dict[str, Any]:
    app = _app()
    history = []
    for s in _work_states():
        inputs = s.get("inputs") or {}
        if inputs.get("_recipe"):
            history.append({**_work_item(s), "recipe": inputs.get("_recipe"), "trigger": inputs.get("_trigger")})
        if len(history) >= 60:
            break
    return {"enabled": factory_mod.has("schedules") and app.settings.schedules_enabled, "timezone": app.settings.timezone,
            "upcoming": upcoming(days), "history": history, "recipes": app.list_schedules()}


# ---------------------------------------------------------------------------
# Project knowledge
# ---------------------------------------------------------------------------


def _knowledge_dir() -> Path:
    return factory_mod.root() / "knowledge"


@router.get("/project")
def project() -> dict[str, Any]:
    cfg = factory_mod.config()
    kd = _knowledge_dir()
    docs = []
    for f in sorted(kd.glob("*.md")) if kd.is_dir() else []:
        docs.append({"name": f.name, "size": f.stat().st_size, "updated_at": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat()})
    codebase = []
    cb = kd / "codebase"
    if cb.is_dir():
        codebase = sorted(p.relative_to(cb).as_posix() for p in cb.rglob("*.md"))
    freshness = None
    fj = cb / "freshness.json"
    if fj.exists():
        try:
            freshness = json.loads(fj.read_text(encoding="utf-8"))
            for repo in freshness.get("repos", []) if isinstance(freshness, dict) else []:
                path = repo.get("path") or repo.get("repo")
                if path and Path(path).exists():
                    head = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
                    repo["current_head"] = head
                    repo["stale"] = bool(head and repo.get("head") and head != repo.get("head"))
        except ValueError:
            freshness = None
    baseline = None
    bj = kd / "baseline.json"
    if bj.exists():
        try:
            b = json.loads(bj.read_text(encoding="utf-8"))
            baseline = {"failures": b.get("failures", []), "skipped": b.get("skipped", [])}
        except ValueError:
            pass
    return {
        "workspaces": [{**w.model_dump(), "abs_path": str(p), "exists": p.exists()} for w, p in cfg.workspace_paths()],
        "health": project_health(), "docs": docs, "codebase": codebase, "freshness": freshness, "baseline": baseline,
        "pipelines": sorted(e.id for e in _app().library.list()),
    }


class TextBody(BaseModel):
    content: str


@router.get("/project/doc")
def project_doc(name: str) -> dict[str, Any]:
    kd = _knowledge_dir().resolve()
    f = (kd / name).resolve()
    if kd not in f.parents or not f.is_file() or f.suffix != ".md":
        raise HTTPException(404, "no such document")
    return {"name": name, "content": f.read_text(encoding="utf-8", errors="replace")}


@router.put("/project/doc")
def save_project_doc(name: str, body: TextBody) -> dict[str, Any]:
    kd = _knowledge_dir().resolve()
    f = (kd / name).resolve()
    if kd not in f.parents or f.suffix != ".md" or not NAME_RE.fullmatch(f.name):
        raise HTTPException(400, "knowledge documents are .md files inside knowledge/")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body.content, encoding="utf-8")
    return {"saved": name}


# ---------------------------------------------------------------------------
# Workflows: processes and pipelines, as one list
# ---------------------------------------------------------------------------


@router.get("/workflows")
def workflows() -> list[dict[str, Any]]:
    app = _app()
    out = []
    for p in app.procs_lib.list():
        team = app.teams_lib.get(p.default_team) if p.default_team else None
        out.append({
            "id": p.id, "kind": "process", "name": p.name, "description": p.description, "icon": p.icon, "default_team": p.default_team,
            "team_name": team.name if team else None,
            "steps": [{"id": s.id, "title": s.title, "assign": s.assign, "checks": list(s.check), "flow": s.flow, "done_when": s.done_when} for s in p.steps],
            "rules": p.rules, "inputs": [i.model_dump() for i in p.inputs],
        })
    for e in app.library.list():
        if e.spec.playbook is not None:
            continue
        def flat(phases, depth=0):
            items = []
            for ph in phases:
                d = ph.model_dump() if hasattr(ph, "model_dump") else dict(ph)
                items.append({"id": d.get("id"), "type": d.get("type"), "label": d.get("label") or d.get("id"), "agent": d.get("agent"), "depth": depth,
                              "on_fail": d.get("on_fail"), "when": d.get("when")})
                if d.get("body"):
                    items.extend(flat(getattr(ph, "body", []) or [], depth + 1))
            return items
        out.append({
            "id": e.id, "kind": "pipeline", "name": e.spec.name, "description": e.spec.description, "icon": e.spec.icon,
            "steps": flat(e.spec.phases), "inputs": [i.model_dump() for i in e.spec.inputs], "problems": e.problems,
            "agents": [{"id": a.id, "label": a.label, "description": a.description} for a in e.spec.agents.values()],
        })
    return out


# ---------------------------------------------------------------------------
# The factory itself: configuration, modules, rules, its own history, privacy
# ---------------------------------------------------------------------------


def _git(*args: str) -> str:
    root = factory_mod.root()
    if not (root / ".git").exists():
        return ""
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False).stdout


@router.get("/factory")
def factory_overview() -> dict[str, Any]:
    app = _app()
    cfg = factory_mod.config()
    root = factory_mod.root()
    lock = None
    if (root / "factory.lock").exists():
        try:
            lk = json.loads((root / "factory.lock").read_text(encoding="utf-8"))
            lock = {"generated_at": lk.get("generated_at"), "kernel": lk.get("kernel"), "modules": lk.get("modules"), "msf_version": lk.get("msf_version")}
        except ValueError:
            lock = None
    history = []
    for line in _git("log", "--format=%H%x1f%s%x1f%aI", "-30").splitlines():
        sha, subject, at = (line.split("\x1f") + ["", "", ""])[:3]
        history.append({"sha": sha, "subject": subject, "at": at})
    local = [ln for ln in _git("status", "--porcelain").splitlines() if ln.strip()]
    ahead = len([c for c in _git("rev-list", "upstream..main").splitlines() if c.strip()]) if (root / ".git").exists() else 0
    changelog = []
    cl = root / "changelog.jsonl"
    if cl.exists():
        for line in cl.read_text(encoding="utf-8").splitlines()[-30:]:
            try:
                changelog.append(json.loads(line))
            except ValueError:
                pass
    from swarm.providers import list_providers  # noqa: PLC0415

    modules = []
    for m in app.MODULES.all():
        modules.append({"id": m.id, "title": m.meta.get("title", m.id), "version": m.meta.get("version", ""), "category": m.meta.get("category", ""),
                        "summary": m.meta.get("summary", ""), "icon": m.meta.get("icon", ""), "has_settings": bool(m.settings_schema),
                        "commands": [c.name for c in m.commands], "error": app.MODULES.errors.get(m.id)})
    return {
        "config": {**cfg.model_dump(mode="json"), "root": str(root)}, "lock": lock, "modules": modules,
        "history": history, "changelog": changelog, "local_changes": local, "commits_since_generation": ahead,
        "metafactory_reachable": bool((cfg.metafactory or {}).get("repo")) and Path((cfg.metafactory or {}).get("repo", "")).joinpath("metafactory").exists(),
        "providers": list_providers(), "rules": rules_list(),
    }


def rules_list() -> list[dict[str, Any]]:
    d = factory_mod.rules_dir()
    if not d.is_dir():
        return []
    lock = {}
    lf = factory_mod.root() / "factory.lock"
    if lf.exists():
        try:
            lock = json.loads(lf.read_text(encoding="utf-8")).get("files", {})
        except ValueError:
            lock = {}
    out = []
    for f in sorted(d.glob("*.md")):
        origin = (lock.get(f"rules/{f.name}") or {}).get("origin", "local")
        first = next((ln.lstrip("# ").strip() for ln in f.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()), f.stem)
        out.append({"name": f.name, "title": first, "origin": origin, "size": f.stat().st_size})
    return out


@router.get("/rules/{name}")
def get_rule(name: str) -> dict[str, Any]:
    if not NAME_RE.fullmatch(name):
        raise HTTPException(400, "bad name")
    f = factory_mod.rules_dir() / name
    if not f.exists():
        raise HTTPException(404, "no such rule")
    return {"name": name, "content": f.read_text(encoding="utf-8", errors="replace")}


@router.put("/rules/{name}")
def put_rule(name: str, body: TextBody) -> dict[str, Any]:
    if not NAME_RE.fullmatch(name):
        raise HTTPException(400, "rule files are <name>.md")
    d = factory_mod.rules_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(body.content, encoding="utf-8")
    return {"saved": name}


@router.delete("/rules/{name}")
def delete_rule(name: str) -> dict[str, Any]:
    if not NAME_RE.fullmatch(name):
        raise HTTPException(400, "bad name")
    f = factory_mod.rules_dir() / name
    if f.exists():
        f.unlink()
    return {"deleted": name}


@router.get("/privacy")
def privacy_status() -> dict[str, Any]:
    from swarm import privacy  # noqa: PLC0415

    cfg = factory_mod.config()
    repos: dict[str, Path] = {}
    for cand in [factory_mod.root().parent, *[p for _, p in cfg.workspace_paths()]]:
        r = privacy.repo_root(cand) if cand.exists() else None
        if r is not None:
            repos[str(r)] = r
    out = []
    for r in repos.values():
        rep = privacy.check_repo(r)
        out.append({"repo": str(r), "excluded": rep.excluded, "tracked": rep.tracked, "visible": rep.visible, "hook": rep.hook, "ok": rep.ok})
    return {"repos": out, "ok": all(x["ok"] for x in out)}


@router.post("/privacy/fix")
def privacy_fix(install_hook: bool = False) -> dict[str, Any]:
    from swarm import privacy  # noqa: PLC0415

    st = privacy_status()
    hooks = {}
    for r in st["repos"]:
        privacy.exclude(Path(r["repo"]))
        if install_hook:
            hooks[r["repo"]] = privacy.install_hook(Path(r["repo"]))
    return {**privacy_status(), "hooks": hooks}


@router.get("/interactive")
def interactive_status() -> dict[str, Any]:
    from swarm import interactive  # noqa: PLC0415

    out = []
    for ws in interactive.workspaces():
        man = interactive._manifest(ws)  # noqa: SLF001
        out.append({"workspace": str(ws), "rendered": {k: len(v) for k, v in man.items()}})
    return {"workspaces": out, "clis": list(interactive.CLIS)}


class RenderBody(BaseModel):
    cli: str
    clean: bool = False


@router.post("/interactive")
def interactive_render(body: RenderBody) -> dict[str, Any]:
    from swarm import interactive  # noqa: PLC0415

    done = {}
    for ws in interactive.workspaces():
        if body.clean:
            done[str(ws)] = interactive.clean(ws, None if body.cli == "all" else body.cli)
        else:
            for cli in (interactive.CLIS if body.cli == "all" else [body.cli]):
                done[f"{ws} [{cli}]"] = interactive.apply(interactive.plan(ws, cli), cli)
    return {"done": {k: len(v) for k, v in done.items()}, **interactive_status()}


# ---------------------------------------------------------------------------
# Area routers: server/views_<area>.py files each export `router` (an APIRouter under /api/v)
# and are mounted here, so screens can grow their own endpoints without touching this file.
# ---------------------------------------------------------------------------


def _area_routers() -> list[Any]:
    import importlib  # noqa: PLC0415

    out = []
    for f in sorted(Path(__file__).parent.glob("views_*.py")):
        mod = importlib.import_module(f"server.{f.stem}")
        r = getattr(mod, "router", None)
        if r is not None:
            out.append(r)
    return out


for _r in _area_routers():
    router.include_router(_r)
