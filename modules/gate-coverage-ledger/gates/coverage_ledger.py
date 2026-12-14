# /// script
# requires-python = ">=3.12"
# ///
"""Coverage ledger: every requirement of the spec is covered by a real test or honestly waived.

Reads ``<run_dir>/coverage.json`` (or the run's ``coverage`` artifact):

    {"requirements": [{"id": "...", "text": "...", "status": "covered|waived|open",
                       "tests": ["path/to/test_file", ...], "reason": "..."}]}

- ``covered`` needs at least one listed test file that exists in the workspace (paths absolute,
  or relative to the workspace / a workspace of the factory). A covered claim with no test on
  disk is not covered.
- ``waived`` needs a non-empty ``reason`` (why it cannot be tested here, or that a human scoped
  it out).
- ``open`` fails the gate: the obligation is known and not yet closed.

Statuses from the gated pipeline's ledger are accepted too: ``untestable`` / ``out_of_scope_plan``
count as waived, ``needs_substrate`` / ``covered_unverified`` as open. ``test_paths`` is accepted
for ``tests`` and ``note`` for ``reason``.

Thin on purpose: whether a test really proves its requirement is the reviewer's judgement; this
gate only refuses a ledger that is missing, empty, or claims what the disk does not back.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, factory_root, log, read_json, verdict  # noqa: E402

WAIVED = {"waived", "untestable", "out_of_scope_plan", "out_of_scope"}
OPEN = {"open", "needs_substrate", "covered_unverified"}

ctx = context()
run_dir = Path(ctx["run_dir"])
ledger = artifact_path(ctx, "coverage")
if not ledger or not ledger.is_file():
    ledger = run_dir / "coverage.json"
data = read_json(ledger)
if data is None:
    verdict(False, f"no coverage ledger at {ledger}: the test designer writes it (one entry per requirement "
            "of the spec) and the reviewer keeps it current")
reqs = data.get("requirements") if isinstance(data, dict) else data
if not isinstance(reqs, list) or not reqs:
    verdict(False, f"coverage ledger {ledger} has no requirements: list every requirement of the spec")


def _roots() -> list[Path]:
    roots = [Path(ctx["workspace"])] if ctx.get("workspace") else []
    roots += [Path(r) for r in ctx.get("repos", []) if isinstance(r, str)]
    try:
        from swarm import factory  # the factory engine's own module, when available

        roots += [Path(p) for _, p in factory.config().workspace_paths()]
    except Exception:  # noqa: BLE001
        pass
    roots.append(factory_root().parent)
    out: list[Path] = []
    for r in roots:
        if r not in out:
            out.append(r)
    return out


ROOTS = _roots()


def exists(raw: str) -> bool:
    p = Path(raw)
    if p.is_absolute():
        return p.is_file()
    return any((r / p).is_file() for r in ROOTS)


problems: list[str] = []
counts = {"covered": 0, "waived": 0, "open": 0}
open_ids: list[str] = []
for i, r in enumerate(reqs):
    if not isinstance(r, dict):
        problems.append(f"entry {i + 1} is not an object")
        continue
    rid = str(r.get("id") or f"#{i + 1}")
    status = str(r.get("status") or "").strip().lower()
    tests: list[Any] = r.get("tests") or r.get("test_paths") or []
    tests = [str(t) for t in tests] if isinstance(tests, list) else [str(tests)]
    reason = str(r.get("reason") or r.get("note") or "").strip()
    if not str(r.get("text") or "").strip():
        problems.append(f"{rid}: no text (state the requirement in a sentence)")
    if status == "covered":
        if not tests:
            problems.append(f"{rid}: covered but lists no tests")
            counts["open"] += 1
            open_ids.append(rid)
            continue
        missing = [t for t in tests if not exists(t)]
        if len(missing) == len(tests):
            problems.append(f"{rid}: covered but none of its tests exist: {', '.join(missing[:3])}")
            counts["open"] += 1
            open_ids.append(rid)
            continue
        if missing:
            log(f"{rid}: listed test(s) not found: {missing}")
        counts["covered"] += 1
    elif status in WAIVED:
        if not reason:
            problems.append(f"{rid}: waived without a reason")
        counts["waived"] += 1
    elif status in OPEN:
        counts["open"] += 1
        open_ids.append(rid)
    else:
        problems.append(f"{rid}: unknown status {status!r} (covered | waived | open)")

summary = f"{len(reqs)} requirement(s): {counts['covered']} covered, {counts['waived']} waived, {counts['open']} open"
detail = {"ledger": str(ledger), "summary": counts, "open": open_ids, "problems": problems}
gate_vars = {"coverage_open": counts["open"], "coverage_total": len(reqs)}
if open_ids or problems:
    head = []
    if open_ids:
        head.append(f"open: {', '.join(open_ids[:10])}" + (" …" if len(open_ids) > 10 else ""))
    if problems:
        head.append(f"{len(problems)} problem(s): " + "; ".join(problems[:5]))
    verdict(False, f"{summary}. Close each open requirement with a real test, or waive it with a reason. "
            + " | ".join(head), detail=detail, vars=gate_vars)
verdict(True, summary, detail=detail, vars=gate_vars)
