"""Quorum: enough members wrote a well-formed memo for a synthesis to mean something.

For every member in ``council/members.json`` checks ``council/members/<id>.md`` exists and carries
``Stance: support|oppose|conditional`` and ``Confidence: <0..1>``. Passes when at least
``max(2, ceil(n/2))`` memos are well formed. Writes ``council/quorum.json`` and sets
``vars.council_stances`` / ``vars.council_missing``.

Stdlib only. Prints one JSON verdict line last.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path

ROSTER_REL = "council/members.json"
MEMO_DIR_REL = "council/members"
QUORUM_REL = "council/quorum.json"
STANCE_RE = re.compile(r"^\**\s*stance\s*\**\s*:\s*\**\s*(support|oppose|conditional)\b", re.I | re.M)
CONF_RE = re.compile(r"^\**\s*confidence\s*\**\s*:\s*\**\s*([01](?:\.\d+)?|\.\d+)", re.I | re.M)


def verdict(passed: bool, reason: str, **kw: object) -> None:
    out = {"passed": passed, "reason": reason, "detail": kw.get("detail") or {},
           "artifacts": kw.get("artifacts") or {}, "vars": kw.get("vars") or {}}
    print(json.dumps(out, default=str), flush=True)
    sys.exit(0)


def main() -> None:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    if not raw:
        verdict(False, "SWARM_GATE_CONTEXT is not set - this script is run by the swarm engine")
    ctx = json.loads(raw)
    run_dir = Path(ctx["run_dir"])
    roster_path = Path((ctx.get("artifacts") or {}).get("council_roster") or run_dir / ROSTER_REL)
    try:
        items = json.loads(roster_path.read_text(encoding="utf-8")).get("items") or []
    except (OSError, ValueError) as exc:
        verdict(False, f"cannot read the council roster {roster_path}: {exc}")

    rows, missing = [], []
    for item in items:
        mid = str(item.get("id"))
        memo = run_dir / MEMO_DIR_REL / f"{mid}.md"
        row = {"id": mid, "title": item.get("title"), "path": str(memo), "stance": None, "confidence": None, "ok": False}
        if not memo.is_file() or memo.stat().st_size == 0:
            row["problem"] = "memo not written"
            missing.append(mid)
        else:
            text = memo.read_text(encoding="utf-8", errors="replace")
            s, c = STANCE_RE.search(text), CONF_RE.search(text)
            row["stance"] = s.group(1).lower() if s else None
            try:
                row["confidence"] = float(c.group(1)) if c else None
            except ValueError:
                row["confidence"] = None
            problems = []
            if not s:
                problems.append("no 'Stance: support|oppose|conditional' line")
            if row["confidence"] is None or not 0.0 <= row["confidence"] <= 1.0:
                problems.append("no 'Confidence: 0.0-1.0' line")
            if problems:
                row["problem"] = "; ".join(problems)
                missing.append(mid)
            else:
                row["ok"] = True
        rows.append(row)

    ok = [r for r in rows if r["ok"]]
    need = max(2, math.ceil(len(items) / 2))
    out = run_dir / QUORUM_REL
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"members": rows, "missing": missing, "quorum": need}, indent=2), encoding="utf-8")
    stances = {r["id"]: {"stance": r["stance"], "confidence": r["confidence"]} for r in ok}
    tally = {k: sum(1 for r in ok if r["stance"] == k) for k in ("support", "oppose", "conditional")}
    vars_ = {"council_stances": stances, "council_missing": missing, "council_tally": tally}
    if len(ok) < need:
        verdict(False, f"only {len(ok)} of {len(items)} memos are well formed (need {need}); missing/malformed: {', '.join(missing)}",
                detail={"members": rows}, artifacts={"council_quorum": str(out)}, vars=vars_)
    reason = f"{len(ok)}/{len(items)} memos well formed - support {tally['support']}, conditional {tally['conditional']}, oppose {tally['oppose']}"
    if missing:
        reason += f"; missing/malformed: {', '.join(missing)}"
    verdict(True, reason, detail={"members": rows}, artifacts={"council_quorum": str(out)}, vars=vars_)


if __name__ == "__main__":
    main()
