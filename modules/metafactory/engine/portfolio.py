"""The portfolio: what every generated factory is doing, read straight from its folder.

Nothing here asks a factory's server: runs come from ``<factory>/runs`` (the kernel's insights
over ``run_state.json``, ``events.jsonl`` and gate outcomes), versions from ``factory.lock``,
local changes from the factory's own git repository (``upstream`` = as generated), and whether
its app is up from a short probe of ``/api/system`` on the port in its ``factory.yaml``.

Only stdlib, PyYAML and ``msf`` (the caller puts ``metafactory/`` on ``sys.path``).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

LIVE = ("running", "pending", "paused", "waiting_rate_limit")


def insights():
    """The kernel's insights module (the app runs on the kernel engine; tests add it to the path)."""
    try:
        from swarm import insights as ins  # noqa: PLC0415
    except ImportError:
        from msf.catalog import repo_root  # noqa: PLC0415

        p = str(repo_root() / "kernel" / "engine")
        if p not in sys.path:
            sys.path.append(p)
        from swarm import insights as ins  # noqa: PLC0415
    return ins


def git(repo: Path, *args: str, timeout: int = 20) -> tuple[int, str]:
    try:
        proc = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(repo), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return proc.returncode, proc.stdout if proc.returncode == 0 else (proc.stderr or proc.stdout)


# ---------------------------------------------------------------------------
# Registry entries with stable keys
# ---------------------------------------------------------------------------


def keyed(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Registry entries with a URL-safe key: the factory id, plus a short path hash when two share it."""
    counts: dict[str, int] = {}
    for e in entries:
        counts[e["id"]] = counts.get(e["id"], 0) + 1
    out = []
    for e in entries:
        k = e["id"] if counts[e["id"]] == 1 else f"{e['id']}-{hashlib.sha1(str(Path(e['path']).resolve()).lower().encode()).hexdigest()[:5]}"
        out.append({**e, "key": k})
    return out


def find(entries: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    return next((e for e in keyed(entries) if e["key"] == key), None)


def config(path: Path) -> dict[str, Any]:
    f = path / "factory.yaml"
    if not f.exists():
        return {}
    try:
        return yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def lock(path: Path) -> dict[str, Any]:
    try:
        return json.loads((path / "factory.lock").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def project_dir(path: Path, cfg: dict[str, Any]) -> str:
    ws = cfg.get("workspaces") or []
    if len(ws) == 1:
        return str((path.parent / (ws[0].get("path") or ".")).resolve())
    return str(path.parent.resolve())


# ---------------------------------------------------------------------------
# Drift (cached catalog hashes: many factories share the same modules)
# ---------------------------------------------------------------------------


class Hashes:
    def __init__(self, catalog):
        self.catalog = catalog
        self._mods: dict[str, str] = {}
        self._kernel: dict[str, str] | None = None

    def module(self, mid: str) -> str | None:
        m = self.catalog.modules.get(mid)
        if m is None:
            return None
        if mid not in self._mods:
            self._mods[mid] = m.content_hash()
        return self._mods[mid]

    def kernel(self) -> dict[str, str]:
        if self._kernel is None:
            from msf.assemble import kernel_version  # noqa: PLC0415

            self._kernel = kernel_version()
        return self._kernel


def drift(path: Path, hashes: Hashes, lk: dict[str, Any] | None = None) -> dict[str, Any]:
    lk = lk if lk is not None else lock(path)
    if not lk:
        return {"behind": False, "kernel": None, "modules": [], "error": "no factory.lock"}
    k = hashes.kernel()
    modules = []
    for m in lk.get("modules", []):
        cur = hashes.catalog.modules.get(m["id"])
        if cur is None:
            modules.append({**m, "status": "removed", "catalog_version": None})
        elif hashes.module(m["id"]) != m.get("hash"):
            modules.append({**m, "status": "changed", "catalog_version": cur.spec.version})
    kernel_behind = (lk.get("kernel") or {}).get("hash") != k["hash"]
    return {"behind": kernel_behind or bool(modules), "kernel": {"factory": lk.get("kernel"), "current": k, "behind": kernel_behind}, "modules": modules}


# ---------------------------------------------------------------------------
# Local changes (what a harvest would look at), without touching the factory
# ---------------------------------------------------------------------------

SKIP = ("knowledge/", "runs/", "factory.lock", "changelog.jsonl", "studio/dist/", ".msf-upgrade/")


def harvested_paths(path: Path) -> dict[str, str]:
    """Files already applied to a catalog branch by an earlier harvest: path -> branch."""
    out: dict[str, str] = {}
    f = path / "changelog.jsonl"
    if not f.exists():
        return out
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("event") == "harvest":
            for p in e.get("applied") or []:
                out[p] = e.get("branch") or ""
        elif e.get("event") == "upgrade":
            out.clear()  # an upgrade regenerates upstream: earlier harvests are folded in or superseded
    return out


def local_changes(path: Path, *, diffs: bool = False) -> list[dict[str, Any]]:
    """Every file that differs from what was generated (committed on main or not), classified
    like a harvest classifies it. Read-only: unlike ``lifecycle.harvest`` it commits nothing."""
    if not (path / ".git").exists():
        return []
    from msf.lifecycle import _target  # noqa: PLC0415

    files = lock(path).get("files", {})
    code, out = git(path, "diff", "--name-status", "upstream")
    if code != 0:
        return []
    rows: list[tuple[str, str]] = []
    for line in out.splitlines():
        status, _, rel = line.partition("\t")
        rows.append((status[:1], rel.split("\t")[-1]))
    code, untracked = git(path, "ls-files", "--others", "--exclude-standard")
    if code == 0:
        rows += [("A", u) for u in untracked.splitlines() if u.strip()]
    done = harvested_paths(path)
    result = []
    for status, rel in rows:
        if not rel or rel.startswith(SKIP) or "__pycache__" in rel:
            continue
        info = files.get(rel, {})
        origin = info.get("origin", "")
        category, target = _target(rel, origin)
        note = ""
        if rel.endswith(("uv.lock", "package-lock.json")):
            category, target, note = "generated", None, "A lock file: it follows the packages this factory installs and is not brought back."
        elif info.get("modified_by") and category == "module":
            category, note = "insert-modified", f"Also changed at generation by {', '.join(info['modified_by'])}: merge it into the catalog by hand."
        item = {"path": rel, "status": status, "origin": origin or "new", "category": category, "target": target,
                "mappable": category in ("kernel", "module") and target is not None, "note": note, "harvested_in": done.get(rel)}
        if diffs:
            item["diff"] = file_diff(path, rel, status)
            item["additions"], item["deletions"] = _counts(item["diff"])
        result.append(item)
    return sorted(result, key=lambda c: (c["category"] != "module", c["category"] != "kernel", c["path"]))


def file_diff(path: Path, rel: str, status: str) -> str:
    if status == "A" and not (git(path, "cat-file", "-e", f"upstream:{rel}")[0] == 0):
        try:
            text = (path / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        lines = text.splitlines()
        return f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + ln for ln in lines[:800])
    return git(path, "diff", "upstream", "--", rel)[1][:20000]


def _counts(diff: str) -> tuple[int, int]:
    a = d = 0
    for ln in diff.splitlines():
        if ln.startswith("+") and not ln.startswith("+++"):
            a += 1
        elif ln.startswith("-") and not ln.startswith("---"):
            d += 1
    return a, d


# ---------------------------------------------------------------------------
# Runs: activity, health, spend, quality
# ---------------------------------------------------------------------------


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _title(ins, st: dict[str, Any]) -> str:
    fn = getattr(ins, "run_title", None)
    return fn(st) if fn else (st.get("title") or st.get("run_id") or "?")


def run_row(ins, st: dict[str, Any]) -> dict[str, Any]:
    wf = ins.workflow_of(st)
    title = _title(ins, st)
    if title == st.get("run_id"):  # no title and no task: name it by what it ran
        title = wf.replace("_", " ").replace("-", " ").capitalize()
    return {"run_id": st.get("run_id"), "title": title, "workflow": wf, "status": st.get("status"),
            "created_at": st.get("created_at"), "started_at": st.get("started_at"), "finished_at": st.get("finished_at"),
            "cost_usd": st.get("total_cost_usd") or 0, "premium_requests": st.get("total_premium_requests") or 0,
            "tokens": (st.get("total_input_tokens") or 0) + (st.get("total_output_tokens") or 0), "error": st.get("error")}


def _check_totals(q: dict[str, Any]) -> dict[str, int]:
    gates = q.get("gates") or []
    return {"passed": sum(int(g.get("passed") or 0) for g in gates), "failed": sum(int(g.get("failed") or 0) for g in gates)}


def runs_summary(path: Path, *, now: datetime | None = None) -> dict[str, Any]:
    ins = insights()
    root = path / "runs"
    now = now or datetime.now(timezone.utc)
    week = now - timedelta(days=7)
    states = [s for s in ins.iter_states(root) if not ins.is_chat(s)] if root.is_dir() else []
    runs_7d = sum(1 for s in states if (_ts(s.get("created_at")) or now) >= week)
    last_activity = max((x for s in states for x in (s.get("finished_at"), s.get("started_at"), s.get("created_at")) if x), default=None, key=lambda x: _ts(x) or now)
    live = [s for s in states if s.get("status") in LIVE]
    finished = [s for s in states if s.get("status") not in LIVE]
    sp = ins.spend(week, now, root=root)["total"] if states else {"usd": 0.0, "input_tokens": 0, "output_tokens": 0, "premium_requests": 0, "sessions": 0}
    q = ins.quality(now - timedelta(days=30), root=root) if states else {"gates": []}
    return {
        "runs_7d": runs_7d, "runs_total": len(states), "working": sum(1 for s in live if s.get("status") != "paused"),
        "waiting": sum(1 for s in live if s.get("status") == "paused"), "last_activity": last_activity,
        "last_run": run_row(ins, finished[0]) if finished else None, "spend_7d": sp, "checks_30d": _check_totals(q),
    }


# ---------------------------------------------------------------------------
# Is its app running?
# ---------------------------------------------------------------------------


def probe(port: int | None, path: Path, timeout: float = 0.6) -> dict[str, Any]:
    if not port:
        return {"running": False, "url": None}
    url = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{url}/api/system", timeout=timeout) as r:  # noqa: S310 — loopback only
            data = json.loads(r.read().decode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001 — anything but an answer means "not running"
        return {"running": False, "url": url}
    f = data.get("factory") or {}
    root = f.get("root")
    try:
        same = bool(root) and Path(root).resolve() == path.resolve()
    except OSError:
        same = False
    if not same and not root:
        same = f.get("id") == config(path).get("id")
    return {"running": same, "url": url, "other": None if same else (f.get("name") or f.get("id") or "another app")}


# ---------------------------------------------------------------------------
# One row of the portfolio, and the whole portfolio
# ---------------------------------------------------------------------------


def summary(entry: dict[str, Any], hashes: Hashes, *, probe_app: bool = True) -> dict[str, Any]:
    path = Path(entry["path"])
    exists = (path / "factory.lock").exists()
    base = {"key": entry.get("key", entry["id"]), "id": entry["id"], "name": entry.get("name") or entry["id"], "kind": entry.get("kind", "factory"),
            "path": str(path), "exists": exists, "generated_at": entry.get("generated_at"), "validated": entry.get("validated")}
    if not exists:
        return base
    cfg = config(path)
    lk = lock(path)
    changes = local_changes(path)
    try:
        runs = runs_summary(path)
    except Exception as exc:  # noqa: BLE001 — one unreadable factory must not hide the others
        runs = {"error": str(exc)}
    port = cfg.get("port")
    return {
        **base,
        "name": cfg.get("name") or base["name"], "description": cfg.get("description") or "",
        "project": project_dir(path, cfg), "port": port, "workspaces": len(cfg.get("workspaces") or []),
        "configured": (path / "knowledge" / "build_status.json").exists(),
        "kernel": lk.get("kernel"), "modules": len(lk.get("modules") or []),
        "runs": runs,
        "drift": drift(path, hashes, lk),
        "local": {"pending": sum(1 for c in changes if not c["harvested_in"]), "harvested": sum(1 for c in changes if c["harvested_in"]),
                  "mappable": sum(1 for c in changes if c["mappable"] and not c["harvested_in"])},
        "app": probe(port, path) if probe_app else {"running": False, "url": f"http://127.0.0.1:{port}" if port else None},
    }


def portfolio(entries: list[dict[str, Any]], catalog, *, probe_app: bool = True) -> dict[str, Any]:
    hashes = Hashes(catalog)
    hashes.kernel()  # once, before the threads
    items = keyed(entries)
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(lambda e: summary(e, hashes, probe_app=probe_app), items))
    present = [r for r in rows if r["exists"]]
    return {
        "factories": rows,
        "totals": {
            "factories": len(present), "missing": len(rows) - len(present),
            "apps_running": sum(1 for r in present if r.get("app", {}).get("running")),
            "runs_7d": sum((r.get("runs") or {}).get("runs_7d", 0) for r in present),
            "working": sum((r.get("runs") or {}).get("working", 0) for r in present),
            "waiting": sum((r.get("runs") or {}).get("waiting", 0) for r in present),
            "spend_7d_usd": round(sum(((r.get("runs") or {}).get("spend_7d") or {}).get("usd", 0) for r in present), 4),
            "behind": sum(1 for r in present if r["drift"]["behind"]),
            "to_harvest": sum(1 for r in present if r["local"]["pending"]),
        },
        "kernel": hashes.kernel(),
    }


def detail(entry: dict[str, Any], catalog) -> dict[str, Any]:
    """Everything the factory page shows."""
    hashes = Hashes(catalog)
    path = Path(entry["path"])
    head = summary(entry, hashes)
    if not head["exists"]:
        return head
    cfg = config(path)
    lk = lock(path)
    ins = insights()
    root = path / "runs"
    now = datetime.now(timezone.utc)
    states = [s for s in ins.iter_states(root) if not ins.is_chat(s)] if root.is_dir() else []
    spend = ins.spend(now - timedelta(days=30), now, root=root) if states else None
    quality = ins.quality(now - timedelta(days=30), root=root) if states else None
    changed = {m["id"]: m for m in head["drift"]["modules"]}
    modules = []
    for m in lk.get("modules", []):
        cur = catalog.modules.get(m["id"])
        st = changed.get(m["id"], {}).get("status", "current")
        modules.append({"id": m["id"], "version": m.get("version"), "status": st,
                        "catalog_version": cur.spec.version if cur else None, "title": cur.spec.title if cur else m["id"],
                        "category": cur.spec.category if cur else "", "icon": cur.spec.icon if cur else "", "summary": cur.spec.summary if cur else ""})
    workspaces = []
    for w in cfg.get("workspaces") or []:
        p = (path.parent / (w.get("path") or ".")).resolve()
        workspaces.append({**w, "abs_path": str(p), "exists": p.exists()})
    history = []
    code, out = git(path, "log", "--format=%h%x1f%s%x1f%aI", "-15", "main")
    if code == 0:
        for line in out.splitlines():
            sha, subject, at = (line.split("\x1f") + ["", "", ""])[:3]
            history.append({"sha": sha, "subject": subject, "at": at})
    changelog = []
    cl = path / "changelog.jsonl"
    if cl.exists():
        for line in cl.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]:
            try:
                changelog.append(json.loads(line))
            except ValueError:
                pass
    return {
        **head,
        "config": {"features": cfg.get("features") or [], "workspaces": workspaces, "settings": cfg.get("settings") or {},
                   "answers": cfg.get("answers") or {}, "port": cfg.get("port"), "kernel_version": cfg.get("kernel_version")},
        "profile": lk.get("profile") or {},
        "generated_at": lk.get("generated_at") or head.get("generated_at"),
        "module_list": modules,
        "recent_runs": [run_row(ins, s) for s in states[:15]],
        "spend_30d": spend, "quality_30d": quality,
        "checks": entry.get("checks"),
        "history": history, "changelog": list(reversed(changelog)),
        "git": (path / ".git").exists(),
    }
