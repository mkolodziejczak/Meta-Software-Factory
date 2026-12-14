"""Code review: read a review's findings.json, list past reviews, list open pull requests."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

PROCESS = "code_review"
SEVERITIES = ("blocker", "major", "minor", "nit")
VERDICT_LABEL = {"approve": "Approve", "request_changes": "Request changes", "comment": "Comment"}


def runs_root() -> Path:
    from swarm import insights  # noqa: PLC0415

    return insights.runs_root()


def run_dir(run_id: str) -> Path | None:
    if not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        return None
    d = runs_root() / run_id
    return d if (d / "run_state.json").exists() else None


def _state(d: Path) -> dict[str, Any]:
    try:
        return json.loads((d / "run_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _norm_verdict(v: Any) -> str:
    return str(v or "").strip().lower().replace(" ", "_").replace("-", "_")


def _clean(item: dict[str, Any], i: int) -> dict[str, Any]:
    sev = str(item.get("severity") or "").strip().lower()
    line = item.get("line")
    try:
        line = int(line) if line not in (None, "") else None
    except (TypeError, ValueError):
        line = None
    return {
        "id": str(item.get("id") or f"F{i + 1}"), "severity": sev if sev in SEVERITIES else "minor",
        "lens": str(item.get("lens") or "").strip().lower() or "general", "file": str(item.get("file") or "").replace("\\", "/"),
        "line": line, "title": str(item.get("title") or "").strip(), "explanation": str(item.get("explanation") or "").strip(),
        "suggestion": str(item.get("suggestion") or "").strip(),
    }


def findings(run_id: str) -> dict[str, Any] | None:
    """The review's findings, normalised for display; None when the run does not exist."""
    d = run_dir(run_id)
    if d is None:
        return None
    st = _state(d)
    f = d / "findings.json"
    base = {"run_id": run_id, "process_id": st.get("process_id"), "status": st.get("status"), "is_review": st.get("process_id") == PROCESS}
    if not f.is_file():
        return {**base, "exists": False, "findings": [], "counts": {s: 0 for s in SEVERITIES}}
    try:
        raw = json.loads(f.read_text(encoding="utf-8", errors="replace"))
    except ValueError as exc:
        return {**base, "exists": True, "error": f"findings.json is not valid JSON: {exc}", "findings": [], "counts": {s: 0 for s in SEVERITIES}}
    if isinstance(raw, list):
        raw = {"findings": raw}
    items = [_clean(x, i) for i, x in enumerate(raw.get("findings") or []) if isinstance(x, dict)]
    order = {s: i for i, s in enumerate(SEVERITIES)}
    items.sort(key=lambda x: order[x["severity"]])
    counts = {s: sum(1 for x in items if x["severity"] == s) for s in SEVERITIES}
    v = _norm_verdict(raw.get("verdict"))
    return {**base, "exists": True, "target": str(raw.get("target") or ""), "verdict": v if v in VERDICT_LABEL else None,
            "summary": str(raw.get("summary") or ""), "findings": items, "counts": counts,
            "lenses": sorted({x["lens"] for x in items})}


def markdown(data: dict[str, Any], title: str = "") -> str:
    """The review as Markdown, ready to paste into a pull request or an issue."""
    lines = [f"## Code review{': ' + data['target'] if data.get('target') else (': ' + title if title else '')}", ""]
    if data.get("verdict"):
        lines += [f"**Verdict: {VERDICT_LABEL[data['verdict']]}**", ""]
    if data.get("summary"):
        lines += [data["summary"].strip(), ""]
    c = data.get("counts") or {}
    if data.get("findings"):
        lines += [", ".join(f"{c.get(s, 0)} {s}" for s in SEVERITIES), ""]
    else:
        lines += ["No findings.", ""]
    for sev in SEVERITIES:
        group = [x for x in data.get("findings") or [] if x["severity"] == sev]
        if not group:
            continue
        lines += [f"### {sev.capitalize()} ({len(group)})", ""]
        for x in group:
            where = f"`{x['file']}{':' + str(x['line']) if x['line'] else ''}`" if x["file"] else ""
            lines.append(f"- **{x['id']} {x['title']}** {where} ({x['lens']})")
            if x["explanation"]:
                lines += ["", "  " + x["explanation"].replace("\n", "\n  ")]
            if x["suggestion"]:
                lines += ["", "  Suggestion: " + x["suggestion"].replace("\n", "\n  ")]
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def reviews(limit: int = 20) -> list[dict[str, Any]]:
    """Recent code reviews, newest first, with their verdict and counts."""
    root = runs_root()
    if not root.is_dir():
        return []
    out = []
    for d in root.iterdir():
        f = d / "run_state.json"
        if not d.is_dir() or not f.exists():
            continue
        st = _state(d)
        if st.get("process_id") != PROCESS:
            continue
        data = findings(d.name) or {}
        task = (st.get("inputs") or {}).get("target") or (st.get("inputs") or {}).get("task") or ""
        if isinstance(task, list):
            task = ", ".join(map(str, task))
        out.append({"run_id": d.name, "title": st.get("title") or str(task).strip().split("\n")[0][:120] or d.name,
                    "status": st.get("status"), "created_at": st.get("created_at"), "finished_at": st.get("finished_at"),
                    "verdict": data.get("verdict"), "counts": data.get("counts"), "target": data.get("target")})
    out.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return out[:limit]


def pulls() -> dict[str, Any]:
    """Open pull requests of every workspace repository (needs the GitHub CLI, signed in)."""
    gh = shutil.which("gh")
    if not gh:
        return {"gh": False, "workspaces": []}
    from swarm import factory  # noqa: PLC0415

    out = []
    for ws, path in factory.config().workspace_paths():
        entry: dict[str, Any] = {"id": ws.id, "path": str(path), "pulls": []}
        try:
            proc = subprocess.run([gh, "pr", "list", "--state", "open", "--limit", "20", "--json",
                                   "number,title,headRefName,baseRefName,author,updatedAt,url,isDraft"],
                                  cwd=path, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            entry["error"] = str(exc)
            out.append(entry)
            continue
        if proc.returncode != 0:
            entry["error"] = (proc.stderr or proc.stdout).strip()[-400:] or "gh pr list failed"
        else:
            try:
                entry["pulls"] = json.loads(proc.stdout or "[]")
            except ValueError:
                entry["error"] = "gh returned something that is not JSON"
        out.append(entry)
    return {"gh": True, "workspaces": out}


def refs() -> list[dict[str, Any]]:
    """Local branches of every workspace repository (to pick a branch to review)."""
    from swarm import changes, factory  # noqa: PLC0415

    out = []
    for ws, path in factory.config().workspace_paths():
        for repo in changes.find_repos(path) if path.exists() else []:
            proc = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads"],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
            cur = subprocess.run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False).stdout.strip()
            names = [n for n in proc.stdout.splitlines() if n and not n.startswith("factory/")]
            out.append({"workspace": ws.id, "repo": str(repo), "current": cur, "branches": names[:50]})
    return out
