# /// script
# requires-python = ">=3.12"
# ///
"""Validate the coverage ledger's SHAPE and enforce the one invariant that keeps
it honest: a requirement claimed ``covered`` must point at a test file that
exists on disk. A "covered" claim with no test behind it is exactly the false
confidence the ledger exists to expose — it is downgraded to
``covered_unverified`` and surfaced, never trusted.

Sets ``vars.coverage_open`` so the review<->fix loop's ``until`` can require
coverage to be closed as well as the reviewer to be satisfied.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, log, read_json, verdict  # noqa: E402

STATUSES = {"covered", "covered_unverified", "needs_substrate", "out_of_scope_plan", "untestable"}
OPEN = {"covered_unverified", "needs_substrate"}

ctx = context()
roots = [Path(ctx["workspace"]), *(Path(r) for r in ctx.get("repos", []))]
# The live ledger once the reviewer has rewritten it; the designer's original before.
ledger_path = artifact_path(ctx, "coverage") or artifact_path(ctx, "designer_coverage")
data = read_json(ledger_path)
if data is None:
    verdict(False, f"no coverage ledger at {ledger_path}")
reqs = data.get("requirements") if isinstance(data, dict) else data
if not isinstance(reqs, list):
    verdict(False, "coverage ledger has no 'requirements' list")


def exists(raw: str) -> bool:
    c = Path(raw)
    if c.is_absolute():
        return c.exists()
    return any((r / c).exists() for r in roots)


downgraded: list[str] = []
counts: dict[str, int] = {s: 0 for s in STATUSES}
cleaned = []
for i, r in enumerate(reqs):
    if not isinstance(r, dict):
        continue
    rid = str(r.get("id") or f"req-{i + 1}")
    status = str(r.get("status") or "").strip()
    if status not in STATUSES:
        status = "covered_unverified"
    tests = [str(t) for t in (r.get("tests") or r.get("test_paths") or [])]
    if status == "covered" and not any(exists(t) for t in tests):
        downgraded.append(rid)
        status = "covered_unverified"
    counts[status] += 1
    cleaned.append({**r, "id": rid, "status": status, "tests": tests})

out = Path(ctx["run_dir"]) / "coverage.json"
out.write_text(json.dumps({"requirements": cleaned, "summary": counts}, indent=2), encoding="utf-8")
open_count = sum(counts[s] for s in OPEN)
if downgraded:
    log(f"downgraded {len(downgraded)} 'covered' claim(s) with no test on disk: {downgraded[:10]}")
verdict(
    True,
    f"{len(cleaned)} obligation(s): {counts['covered']} covered, {open_count} open, "
    f"{counts['out_of_scope_plan']} plan-decided, {counts['untestable']} waived",
    detail={"summary": counts, "downgraded": downgraded},
    artifacts={"coverage": str(out)},
    vars={"coverage_open": open_count, "coverage_total": len(cleaned)},
)
