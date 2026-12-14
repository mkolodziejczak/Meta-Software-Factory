"""The decision memo has every section the person deciding relies on.

Checks ``decision_memo.md`` for a ``Status: recommended|conditional|deadlocked`` line and the
``##`` sections Summary, Ranked recommendations, Member stances, Dissent, Trade-offs,
Next actions, Open questions - each non-empty. Answers a yes/no question about shape only;
it never judges whether the recommendation is right.

Stdlib only. Prints one JSON verdict line last.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

MEMO_REL = "decision_memo.md"
SECTIONS = ["summary", "ranked recommendations", "member stances", "dissent", "trade-offs", "next actions", "open questions"]
STATUS_RE = re.compile(r"^\**\s*status\s*\**\s*:\s*\**\s*(recommended|conditional|deadlocked)\b", re.I | re.M)


def verdict(passed: bool, reason: str, **kw: object) -> None:
    out = {"passed": passed, "reason": reason, "detail": kw.get("detail") or {},
           "artifacts": kw.get("artifacts") or {}, "vars": kw.get("vars") or {}}
    print(json.dumps(out, default=str), flush=True)
    sys.exit(0)


def norm(title: str) -> str:
    return re.sub(r"[\s_]+", " ", re.sub(r"^\d+[.)]\s*", "", title.strip().strip("#*").strip())).lower().replace("trade offs", "trade-offs")


def main() -> None:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    if not raw:
        verdict(False, "SWARM_GATE_CONTEXT is not set - this script is run by the swarm engine")
    ctx = json.loads(raw)
    memo = Path((ctx.get("artifacts") or {}).get("decision_memo") or Path(ctx["run_dir"]) / MEMO_REL)
    if not memo.is_file():
        verdict(False, f"decision memo not written: {memo}")
    text = memo.read_text(encoding="utf-8", errors="replace")

    bodies: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = norm(line[3:])
            bodies.setdefault(current, "")
        elif current is not None:
            bodies[current] += line + "\n"

    problems = []
    status = STATUS_RE.search(text)
    if not status:
        problems.append("no 'Status: recommended|conditional|deadlocked' line")
    for sec in SECTIONS:
        if sec not in bodies:
            problems.append(f"section '## {sec.capitalize()}' missing")
        elif not bodies[sec].strip():
            problems.append(f"section '## {sec.capitalize()}' is empty")
    if problems:
        verdict(False, "decision memo incomplete: " + "; ".join(problems), detail={"problems": problems})
    st = status.group(1).lower()  # type: ignore[union-attr]
    verdict(True, f"decision memo complete (status: {st})", vars={"decision_status": st})


if __name__ == "__main__":
    main()
