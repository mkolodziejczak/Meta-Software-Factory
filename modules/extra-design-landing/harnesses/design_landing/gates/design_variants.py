"""Derive the variant work list from the ``directions`` input (or the three defaults).

``directions``: one per line, up to 3, optionally ``name: description``. Empty = minimal, bold,
editorial. Writes ``variants/variants.json`` as ``{"items": [{id, title, direction}]}``.

Stdlib only. Prints one JSON verdict line last.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

LIST_REL = "variants/variants.json"
MAX_VARIANTS = 3
DEFAULTS = [
    ("minimal", "Minimal", "Generous whitespace, a single accent colour, restrained type scale, subtle borders, "
     "no decorative motion. Clarity through reduction."),
    ("bold", "Bold", "Large type, high-contrast blocks of brand colour, a hero-dominant layout, heavy weights, "
     "confident shapes built from token colours."),
    ("editorial", "Editorial", "Text-led and magazine-paced: strong heading/body type contrast, an asymmetric "
     "grid, pull quotes, restrained accents."),
]


def verdict(passed: bool, reason: str, **kw: object) -> None:
    out = {"passed": passed, "reason": reason, "detail": kw.get("detail") or {},
           "artifacts": kw.get("artifacts") or {}, "vars": kw.get("vars") or {}}
    print(json.dumps(out, default=str), flush=True)
    sys.exit(0)


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if not s or not s[0].isalpha():
        s = "v_" + s
    return s[:32]


def main() -> None:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    if not raw:
        verdict(False, "SWARM_GATE_CONTEXT is not set - this script is run by the swarm engine")
    ctx = json.loads(raw)
    run_dir = Path(ctx["run_dir"])
    text = str((ctx.get("inputs") or {}).get("directions") or "").strip()

    items: list[dict] = []
    if text:
        lines = [ln.strip(" -*\t") for ln in text.splitlines() if ln.strip(" -*\t")]
        for n, line in enumerate(lines[:MAX_VARIANTS], 1):
            name, sep, desc = line.partition(":")
            if sep and len(name) <= 40 and name.strip():
                title, direction = name.strip(), (desc.strip() or name.strip())
            elif not sep and len(line) <= 40:
                title, direction = line, line
            else:
                title, direction = f"Variant {n}", line
            vid = slug(title)
            while any(i["id"] == vid for i in items):
                vid = f"{vid}_{n}"
            items.append({"id": vid, "title": title, "direction": direction})
        ignored = max(0, len(lines) - MAX_VARIANTS)
    else:
        items = [{"id": i, "title": t, "direction": d} for i, t, d in DEFAULTS]
        ignored = 0

    out = run_dir / LIST_REL
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"items": items}, indent=2, ensure_ascii=False), encoding="utf-8")
    reason = f"{len(items)} variant(s): {', '.join(i['id'] for i in items)}"
    if ignored:
        reason += f" ({ignored} extra direction(s) ignored, max {MAX_VARIANTS})"
    verdict(True, reason, artifacts={"design_variant_list": str(out)},
            vars={"design_variants": [i["id"] for i in items]})


if __name__ == "__main__":
    main()
