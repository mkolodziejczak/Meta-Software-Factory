"""Select the council: turn the lens files into the foreach work list.

Reads every ``lenses/<id>.md`` next to this harness (title = first ``# `` line, optional
``order: N`` line, the rest is the lens text), keeps the subset named in the ``members`` input
(comma separated; empty = all), and writes ``council/members.json`` as ``{"items": [...]}``.
The Contrarian is not a lens: it is its own phase and always speaks last.

Stdlib only. Prints one JSON verdict line last.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROSTER_REL = "council/members.json"
LENS_DIR = Path(__file__).resolve().parents[1] / "lenses"
MIN_MEMBERS = 2


def verdict(passed: bool, reason: str, **kw: object) -> None:
    out = {"passed": passed, "reason": reason, "detail": kw.get("detail") or {},
           "artifacts": kw.get("artifacts") or {}, "vars": kw.get("vars") or {}}
    print(json.dumps(out, default=str), flush=True)
    sys.exit(0)


def load_lenses() -> list[dict]:
    lenses = []
    for path in sorted(LENS_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title, order, body = path.stem, 1000, []
        for line in text.splitlines():
            if line.startswith("# ") and title == path.stem:
                title = line[2:].strip()
                continue
            m = re.fullmatch(r"order:\s*(\d+)\s*", line)
            if m and order == 1000:
                order = int(m.group(1))
                continue
            body.append(line)
        lenses.append({"id": path.stem, "title": title, "order": order,
                       "lens": "\n".join(body).strip()})
    lenses.sort(key=lambda d: (d["order"], d["id"]))
    return lenses


def main() -> None:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    if not raw:
        verdict(False, "SWARM_GATE_CONTEXT is not set - this script is run by the swarm engine")
    ctx = json.loads(raw)
    run_dir = Path(ctx["run_dir"])
    inputs = ctx.get("inputs") or {}

    if not str(inputs.get("question") or "").strip():
        verdict(False, "the decision question is empty - nothing to deliberate")

    lenses = load_lenses()
    if not lenses:
        verdict(False, f"no lens files found in {LENS_DIR}")
    by_id = {lens["id"]: lens for lens in lenses}

    wanted_raw = str(inputs.get("members") or "").strip()
    if wanted_raw:
        wanted = [w.strip().lower().replace("-", "_").replace(" ", "_") for w in re.split(r"[,;\n]", wanted_raw)]
        wanted = [w for w in wanted if w and w != "contrarian"]
        unknown = [w for w in wanted if w not in by_id]
        if unknown:
            verdict(False, f"unknown council member(s): {', '.join(unknown)}; valid: {', '.join(by_id)}",
                    detail={"unknown": unknown, "valid": list(by_id)})
        chosen = [lens for lens in lenses if lens["id"] in set(wanted)]
    else:
        chosen = lenses

    if len(chosen) < MIN_MEMBERS:
        verdict(False, f"a council needs at least {MIN_MEMBERS} members besides the Contrarian (got {len(chosen)})")

    items = [{"id": lens["id"], "title": lens["title"], "lens": lens["lens"]} for lens in chosen]
    out = run_dir / ROSTER_REL
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"items": items}, indent=2, ensure_ascii=False), encoding="utf-8")
    ids = [i["id"] for i in items]
    verdict(True, f"council of {len(items)} + contrarian: {', '.join(ids)}",
            detail={"members": ids}, artifacts={"council_roster": str(out)},
            vars={"council_members": ids, "council_size": len(items)})


if __name__ == "__main__":
    main()
