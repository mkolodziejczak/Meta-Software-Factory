# /// script
# requires-python = ">=3.12"
# ///
"""Retro, last step: validate the recommendations and file the retro in ``knowledge/retros/<date>/``.

``recommendations.json`` must be ``{"recommendations": [...]}`` where every entry has ``id``,
``title``, ``priority`` (P0/P1/P2), ``scope`` (``project``: this project's code, knowledge or
settings; ``factory``: a team, process, pipeline, gate, rule or module that would help every
project, i.e. a candidate to harvest back into the metafactory), ``category``, ``problem``,
``evidence`` (non-empty: run ids, gate names, counts) and ``action``. A failure sends the
synthesis back with the list of problems.

Then copies the reports, the recommendations and the raw KPI / docs-health data into
``knowledge/retros/<YYYY-MM-DD>[-n]/`` and appends the retro to ``knowledge/retros/index.json``.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, knowledge_path, read_json, verdict  # noqa: E402

REPORTS = ("SUMMARY.md", "FAILURES.md", "RECOMMENDATIONS.md", "DOCS_HEALTH.md")
FIELDS = ("id", "title", "priority", "scope", "category", "problem", "evidence", "action")
SCOPES = ("project", "factory")
PRIORITIES = ("P0", "P1", "P2")

ctx = context()
run_dir = Path(ctx["run_dir"])
src = run_dir / "retro" / "out"
problems: list[str] = []
for name in REPORTS:
    p = src / name
    if not p.is_file() or p.stat().st_size == 0:
        problems.append(f"{name} is missing or empty")

data = read_json(src / "recommendations.json")
recs = data.get("recommendations") if isinstance(data, dict) else None
if not isinstance(recs, list):
    problems.append("recommendations.json must be an object with a 'recommendations' list")
    recs = []
ids: set[str] = set()
for i, r in enumerate(recs, 1):
    where = f"recommendation #{i}"
    if not isinstance(r, dict):
        problems.append(f"{where} is not an object")
        continue
    where = f"recommendation {r.get('id') or '#' + str(i)}"
    for f in FIELDS:
        v = r.get(f)
        if v in (None, "", []):
            problems.append(f"{where}: '{f}' is missing")
    if r.get("scope") not in SCOPES:
        problems.append(f"{where}: scope must be one of {SCOPES}, got {r.get('scope')!r}")
    if r.get("scope") == "factory" and not r.get("target"):
        problems.append(f"{where}: a factory recommendation must name its 'target' (team:, process:, harness:, gate:, rule:)")
    if r.get("priority") not in PRIORITIES:
        problems.append(f"{where}: priority must be one of {PRIORITIES}, got {r.get('priority')!r}")
    if r.get("id") in ids:
        problems.append(f"{where}: duplicate id")
    ids.add(str(r.get("id")))
if problems:
    verdict(False, "retro output is incomplete: " + "; ".join(problems[:20]), detail={"problems": problems})

day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
root = knowledge_path("retros")
dest = root / day
n = 1
while dest.exists():
    n += 1
    dest = root / f"{day}-{n}"
shutil.copytree(src, dest)
for name in ("kpis.json", "kpis.md", "docs_health.json"):
    p = run_dir / "retro" / name
    if p.is_file():
        shutil.copyfile(p, dest / name)

factory_recs = [r for r in recs if r["scope"] == "factory"]
index_path = root / "index.json"
index = read_json(index_path) or {"retros": []}
kpis = (read_json(run_dir / "retro" / "kpis.json") or {}).get("kpis", {})
index.setdefault("retros", []).append({
    "dir": dest.name, "run_id": ctx.get("run_id"), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "runs_analysed": kpis.get("runs_total"), "success_rate_pct": kpis.get("success_rate_pct"),
    "recommendations": len(recs), "factory_recommendations": len(factory_recs),
})
index_path.write_text(json.dumps(index, indent=2), encoding="utf-8")

verdict(
    True,
    f"retro filed in knowledge/retros/{dest.name}: {len(recs)} recommendations ({len(factory_recs)} for the factory itself)",
    detail={"dest": str(dest), "factory_recommendations": [r["id"] for r in factory_recs]},
    vars={"retro_dir": str(dest), "retro_factory_recommendations": len(factory_recs)},
)
