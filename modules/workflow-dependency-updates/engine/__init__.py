"""Dependency updates: what the last scan found, and what each update run did.

Reads what the pipeline's gates write into a run folder (``outdated.json``, ``batches.json``,
``deps/batches/<id>/state.json`` and ``result.json``, ``deps/results.json``,
``deps/audit_after.json``); it keeps no state of its own.

Routes (``/api/m/workflow-dependency-updates``):

- ``GET /latest``: the newest scan of any run: per surface and ecosystem the outdated counts by
  update kind, the advisories, the notes, and that run's batches.
- ``GET /runs/{run_id}``: one run: its scan, its batches with their outcome, what was not planned.
- ``POST /start``: start the pipeline (body: ``{workspace?, majors?, ecosystems?, ignore?}``).

CLI: ``factory deps`` (the last scan), ``factory deps show <run id>``, ``factory deps update``
(starts the pipeline through the running factory; agents use it, the weekly recipe too).
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

MID = "workflow-dependency-updates"
HARNESS = "dependency_updates"


PHASE_WORDS = {"batch_floor": "the regression floor", "batch_verify": "the check that the manifest and lockfile changed as planned",
               "batch_start": "the snapshot of the manifests", "apply_batch": "the updater"}


def humanize_reason(text: str | None) -> str | None:
    """'gate batch_floor still failing after 2 retries: …' -> 'The regression floor still failed after 2 retries: …'."""
    if not text:
        return text
    m = re.match(r"^gate (\w+) (?:still failing after (\d+) retr(?:y|ies)|failed): ?(.*)$", text, re.S)
    if m:
        what = PHASE_WORDS.get(m.group(1), m.group(1).replace("_", " "))
        when = f" after {m.group(2)} retr{'y' if m.group(2) == '1' else 'ies'}" if m.group(2) else ""
        return f"{what[0].upper()}{what[1:]} still failed{when}: {m.group(3)}"
    return text


def _vt(v: str | None) -> tuple[int, ...] | None:
    nums = [int(x) for x in re.findall(r"\d+", re.split(r"[-+\s]", str(v or "").strip().lstrip("^~=v"), maxsplit=1)[0])[:3]]
    return tuple(nums + [0] * (3 - len(nums))) if nums else None


def _kind(cur: str | None, latest: str | None) -> str:
    c, lt = _vt(cur), _vt(latest)
    if c is None or lt is None or lt[0] != c[0] or (c[0] == 0 and lt[1] != c[1]):
        return "major"
    return "minor" if lt[1] != c[1] else "patch"


def runs_root() -> Path:
    from swarm import factory  # noqa: PLC0415

    env = os.getenv("SWARM_RUNS")
    return Path(env) if env else factory.root() / "runs"


def _read(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _run_meta(d: Path) -> dict[str, Any]:
    st = _read(d / "run_state.json") or {}
    return {"run_id": st.get("run_id") or d.name, "status": st.get("status"), "harness_id": st.get("harness_id"),
            "created_at": st.get("created_at"), "finished_at": st.get("finished_at"), "workspace": st.get("workspace")}


def run_dir(run_id: str) -> Path | None:
    if not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        return None
    d = runs_root() / run_id
    return d if d.is_dir() else None


def batches_view(d: Path) -> dict[str, Any]:
    """The plan with each batch's outcome so far (live while the run works)."""
    plan = _read(d / "batches.json") or {}
    st_run = _read(d / "run_state.json") or {}
    phases = st_run.get("phases") or {}
    current = None
    for rec in phases.values():
        if isinstance(rec, dict) and rec.get("phase_id") == "update" and rec.get("item") and rec.get("status") == "running":
            current = rec["item"]
    out = []
    for b in plan.get("items") or []:
        bd = d / "deps" / "batches" / str(b.get("id"))
        st = _read(bd / "state.json") or {}
        result = _read(bd / "result.json") or st.get("result") or {}
        status = st.get("status") or "planned"
        if status == "started":
            status = "working" if current == b.get("id") and st_run.get("status") in ("running", "pending", None) else "failed"
        reason = st.get("reason") or (result.get("reason") if status == "skipped" else None)
        if status == "failed":
            for rec in phases.values():
                if isinstance(rec, dict) and rec.get("item") == b.get("id") and rec.get("error"):
                    reason = rec["error"]
        reason = humanize_reason(reason)
        updated = {u.get("name"): u for u in st.get("updated") or []}
        held = {h.get("name"): h for h in st.get("held_back") or []}
        pk = []
        for e in b.get("packages") or []:
            n = e.get("name")
            pk.append({**e, "now": (updated.get(n) or {}).get("to"), "held_back": (held.get(n) or {}).get("reason")})
        out.append({"id": b.get("id"), "title": b.get("title"), "kind": b.get("kind"), "risk": b.get("risk"), "ecosystem": b.get("ecosystem"),
                    "tool": b.get("tool"), "surface": b.get("surface"), "status": status, "reason": reason, "packages": pk,
                    "breaking_changes": result.get("breaking_changes") or [], "notes": result.get("notes") or "",
                    "summary": (bd / "summary.md").read_text(encoding="utf-8", errors="replace") if (bd / "summary.md").is_file() else None})
    return {"policy": plan.get("policy"), "items": out, "skipped": plan.get("skipped") or [], "planned": bool(plan)}


def ecosystem_summary(scan: dict[str, Any]) -> list[dict[str, Any]]:
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for s in scan.get("surfaces") or []:
        for e in s.get("ecosystems") or []:
            rows[(s["surface"], e["ecosystem"])] = {"surface": s["surface"], "path": s.get("path"), "ecosystem": e["ecosystem"],
                                                    "label": e.get("label") or e["ecosystem"], "tool": e.get("tool"),
                                                    "checked": e.get("outdated") is not None, "audited": e.get("audited") is not None,
                                                    "outdated": 0, "patch": 0, "minor": 0, "major": 0, "advisories": 0, "security": 0}
    for p in scan.get("packages") or []:
        r = rows.get((p["surface"], p["ecosystem"]))
        if r is not None:
            r["outdated"] += 1
            r[p.get("update") or "major"] = r.get(p.get("update") or "major", 0) + 1
            r["security"] += 1 if p.get("advisories") else 0
    for a in scan.get("advisories") or []:
        r = rows.get((a["surface"], a["ecosystem"]))
        if r is not None and not a.get("waived"):
            r["advisories"] += 1
    return list(rows.values())


SEVERITY_ORDER = ("critical", "high", "moderate", "medium", "low")


def current_state(d: Path, scan: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The scan as it stands after the run's updates: updated packages at their new version (gone
    when that is the latest), advisories as re-scanned after the updates. Returns (state, outcome)."""
    plan = _read(d / "batches.json") or {}
    where = {b.get("id"): (b.get("ecosystem"), b.get("surface")) for b in plan.get("items") or []}
    now: dict[tuple[str, str, str], str] = {}
    outcome = {"updated_batches": 0, "updated_packages": 0, "not_updated_batches": 0, "advisories_fixed": None}
    for bid, (eco, surface) in where.items():
        st = _read(d / "deps" / "batches" / str(bid) / "state.json") or {}
        if st.get("status") == "updated":
            outcome["updated_batches"] += 1
            for u in st.get("updated") or []:
                if u.get("to"):
                    now[(str(eco), str(surface), str(u.get("name")))] = str(u["to"])
                    outcome["updated_packages"] += 1
        elif st.get("status") in ("skipped", "reverted"):
            outcome["not_updated_batches"] += 1
    packages = []
    for p in scan.get("packages") or []:
        p = dict(p)
        to = now.get((p["ecosystem"], p["surface"], p["name"]))
        if to:
            if (_vt(to) or (0,)) >= (_vt(p.get("latest")) or (0,)):
                continue
            p["current"], p["update"] = to, _kind(to, p.get("latest"))
        packages.append(p)
    advisories = [a for a in scan.get("advisories") or [] if not a.get("waived")]
    after = _read(d / "deps" / "audit_after.json")
    if isinstance(after, dict):
        advisories = [a for a in (after.get("remaining") or []) + (after.get("new") or []) if not a.get("waived")]
        outcome["advisories_fixed"] = len(after.get("fixed") or [])
    by = {"patch": 0, "minor": 0, "major": 0}
    for p in packages:
        by[p.get("update") or "major"] = by.get(p.get("update") or "major", 0) + 1
    sev: dict[str, int] = {}
    for a in advisories:
        sev[a.get("severity") or "unknown"] = sev.get(a.get("severity") or "unknown", 0) + 1
    adv_keys = {(a.get("ecosystem"), a.get("surface"), str(a.get("package") or "").lower()) for a in advisories}
    counts = {"outdated": len(packages), "by_update": by, "advisories": len(advisories), "by_severity": sev,
              "security": sum(1 for p in packages if (p["ecosystem"], p["surface"], p["name"].lower()) in adv_keys)}
    return {**scan, "packages": packages, "advisories": advisories, "counts": counts}, outcome


def latest() -> dict[str, Any]:
    root = runs_root()
    scans = sorted(root.glob("*/outdated.json"), key=lambda p: p.stat().st_mtime, reverse=True) if root.is_dir() else []
    if not scans:
        return {"scan": None}
    d = scans[0].parent
    scan = _read(scans[0]) or {}
    state, outcome = current_state(d, scan)
    adv = sorted(state["advisories"], key=lambda a: SEVERITY_ORDER.index(a["severity"]) if a.get("severity") in SEVERITY_ORDER else 9)
    runs = [_run_meta(p.parent) for p in scans[:8]]
    return {"scan": {"run": _run_meta(d), "generated_at": scan.get("generated_at"), "counts": state["counts"], "before": scan.get("counts") or {},
                     "outcome": outcome, "ecosystems": ecosystem_summary(state), "advisories": adv[:50], "notes": scan.get("notes") or []},
            "batches": batches_view(d), "runs": runs}


def run_view(run_id: str) -> dict[str, Any] | None:
    d = run_dir(run_id)
    if d is None:
        return None
    scan = _read(d / "outdated.json")
    return {"run": _run_meta(d), "scanned": scan is not None,
            "scan": {"generated_at": scan.get("generated_at"), "counts": scan.get("counts") or {}, "ecosystems": ecosystem_summary(scan),
                     "notes": scan.get("notes") or []} if scan else None,
            "batches": batches_view(d), "results": _read(d / "deps" / "results.json"), "audit_after": _read(d / "deps" / "audit_after.json")}


# ---------------------------------------------------------------------------
# Starting the pipeline
# ---------------------------------------------------------------------------

def _inputs(majors: str | None, ecosystems: str | None, ignore: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if majors:
        out["majors"] = majors
    if ecosystems:
        out["ecosystems"] = ecosystems
    if ignore:
        out["ignore"] = ignore
    return out


def start_in_server(body: dict[str, Any]) -> dict[str, Any]:
    app = sys.modules.get("server.app")
    if app is None:
        raise RuntimeError("the factory server is not running in this process")
    launch = app.LaunchRun(harness_id=HARNESS, workspace=str(body.get("workspace") or ""), title="Update dependencies",
                           inputs=_inputs(body.get("majors"), body.get("ecosystems"), body.get("ignore")))
    return app._launch(launch)  # noqa: SLF001


def server_url() -> str:
    env = os.getenv("SWARM_SERVER_URL", "").rstrip("/")
    if env:
        return env
    from swarm import factory  # noqa: PLC0415

    return f"http://127.0.0.1:{factory.config().port}"


def start_over_http(inputs: dict[str, Any], workspace: str = "") -> dict[str, Any]:
    req = urllib.request.Request(f"{server_url()}/api/runs", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"harness_id": HARNESS, "workspace": workspace, "inputs": inputs, "title": "Update dependencies"}).encode())
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 — the factory's own local server
        return json.loads(r.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def _print_latest(data: dict[str, Any]) -> None:
    s = data.get("scan")
    if not s:
        print("no dependency scan yet: run `factory deps update` (or Update dependencies on Project > Dependencies)")
        return
    c = s["counts"]
    by = c.get("by_update") or {}
    print(f"last scan {s.get('generated_at')} by run {s['run']['run_id']} ({s['run'].get('status')})")
    print(f"{c.get('outdated', 0)} outdated: {by.get('patch', 0)} patch, {by.get('minor', 0)} minor, {by.get('major', 0)} major; {c.get('advisories', 0)} advisories")
    for e in s["ecosystems"]:
        state = f"{e['outdated']} outdated ({e['patch']} patch, {e['minor']} minor, {e['major']} major)" if e["checked"] else "not checked"
        print(f"  {e['surface']:<18} {e['label']:<14} {state}; {e['advisories']} advisories")
    for a in s["advisories"][:10]:
        print(f"  advisory {a['severity']:<9} {a['package']} {a['id']}{' fixed in ' + a['fixed_in'] if a.get('fixed_in') else ''}")
    for n in s["notes"][:10]:
        print(f"  note: {n}")


def _print_run(v: dict[str, Any]) -> None:
    print(f"run {v['run']['run_id']} ({v['run'].get('status')})")
    for b in v["batches"]["items"]:
        print(f"  [{b['status']}] {b['id']}: {b['title']}" + (f" ({b['reason']})" if b.get("reason") else ""))
        for p in b["packages"]:
            print(f"      {p['name']} {p.get('current') or '?'} -> {p.get('target')}" + (f" now {p['now']}" if p.get("now") else "") + (f" held back: {p['held_back']}" if p.get("held_back") else ""))
    for s in v["batches"]["skipped"]:
        print(f"  not planned: {s['name']} {s.get('current') or '?'} -> {s.get('latest') or '?'}: {s['reason']}")


def register(ctx: Any) -> None:
    from fastapi import APIRouter, HTTPException  # noqa: PLC0415

    r = APIRouter()

    @r.get("/latest")
    def _latest() -> dict[str, Any]:
        return latest()

    @r.get("/runs/{run_id}")
    def _run(run_id: str) -> dict[str, Any]:
        v = run_view(run_id)
        if v is None:
            raise HTTPException(404, f"no run {run_id}")
        return v

    @r.post("/start")
    def _start(body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            return start_in_server(body or {})
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc

    ctx.add_router(r)

    def setup(p: Any) -> None:
        p.add_argument("action", nargs="?", default="status", choices=["status", "show", "update"],
                       help="status: the last scan; show <run id>: one run's batches; update: start the pipeline")
        p.add_argument("run_id", nargs="?", default=None)
        p.add_argument("--majors", choices=["include", "skip"], default=None, help="update: include or skip major versions this run")
        p.add_argument("--ecosystems", default=None, help="update: only these ecosystems, comma-separated")
        p.add_argument("--ignore", default=None, help="update: also leave these packages alone, comma-separated")
        p.add_argument("--workspace", default="", help="update: the folder to work on (default: the factory's workspace)")
        p.add_argument("--json", action="store_true")

    def run(args: Any) -> int:
        if args.action == "show":
            v = run_view(args.run_id or "")
            if v is None:
                print(f"error: no run {args.run_id!r}; `factory deps` names the last one")
                return 2
            print(json.dumps(v, indent=2)) if args.json else _print_run(v)
            return 0
        if args.action == "update":
            try:
                res = start_over_http(_inputs(args.majors, args.ecosystems, args.ignore), args.workspace)
            except urllib.error.HTTPError as exc:
                print(f"error: the factory refused to start it ({exc.code}): {exc.read().decode('utf-8', 'replace')[:400]}")
                return 2
            except (urllib.error.URLError, OSError) as exc:
                print(f"error: the factory server is not reachable at {server_url()} ({exc}). Start it with `factory serve`, "
                      "or run the pipeline in this terminal with `factory run dependency_updates`.")
                return 2
            print(json.dumps(res, indent=2) if args.json else f"started {res.get('run_id') or (res.get('state') or {}).get('run_id')}: Update dependencies")
            return 0
        data = latest()
        print(json.dumps(data, indent=2)) if args.json else _print_latest(data)
        return 0

    ctx.add_command("deps", "outdated dependencies and dependency-update runs (status | show <run> | update)", setup, run)
