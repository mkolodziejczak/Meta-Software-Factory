# /// script
# requires-python = ">=3.12"
# ///
"""Docs to tasks, first step: the inventory the analyst works from.

Lists every document under the run's documentation path with its sections (headings), the
factory's workflows a task may suggest, and the cards already on the board (so a re-run keeps
the same ids for the same requirements). Writes ``docs_to_tasks/inventory.json`` and
``inventory.md``. Fails when there is no readable documentation.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402
from _docs_tasks_lib import board_lib, doc_files, factory_root, headings, out_dir, workflows, write_json  # noqa: E402

ctx = context()
ws = Path(ctx.get("workspace") or ".")
docs = doc_files(ctx)
if not docs:
    verdict(False, f"no documentation found at {(ctx.get('inputs') or {}).get('docs_path')!r}: point it at a "
                   "Markdown, text or reStructuredText file, or a folder holding them")


def rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(ws.resolve()).as_posix()
    except ValueError:
        return str(p.resolve()).replace("\\", "/")


entries = []
for d in docs:
    p = Path(d)
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        entries.append({"path": rel(p), "error": str(exc)})
        continue
    entries.append({"path": rel(p), "absolute": str(p), "bytes": len(text.encode("utf-8")), "lines": text.count("\n") + 1,
                    "words": len(text.split()), "sections": headings(text)})

bl = board_lib()
board = bl.load(factory_root())
cards = [{"id": c["id"], "title": c["title"], "column": c["column"], "started": bl.is_started(c),
          "docs": sorted({r["path"] for r in c["doc_refs"]})} for c in board["cards"]]
wfs = workflows()
inputs = ctx.get("inputs") or {}
inventory = {"workspace": str(ws), "docs_path": inputs.get("docs_path"), "granularity": inputs.get("granularity") or "normal",
             "documents": entries, "workflows": wfs, "board": cards, "epics": board["epics"]}
out = out_dir(ctx)
write_json(out / "inventory.json", inventory)

md = [f"# Documentation inventory\n\n{len(entries)} document(s) under `{inputs.get('docs_path')}`. "
      f"Granularity: **{inventory['granularity']}**. Paths are relative to the workspace `{ws}`.\n", "## Documents\n"]
for e in entries:
    if e.get("error"):
        md.append(f"- `{e['path']}`: unreadable ({e['error']})")
        continue
    md.append(f"- `{e['path']}` ({e['words']} words)")
    for s in e["sections"]:
        md.append(f"  {'  ' * (s['level'] - 1)}- {s['title']} (line {s['line']})")
md.append("\n## Workflows a task may suggest (`suggested_workflow`)\n")
md += [f"- `{w['id']}` ({w['kind']}): {w['name']}. {w['description']}" for w in wfs] or ["- none: leave suggested_workflow null"]
md.append("\n## Cards already on the board\n")
if cards:
    md.append("Reuse a card's id when your task is the same requirement (its card is updated instead of duplicated). "
              "Cards marked started are not changed by this import; do not plan their work again.\n")
    md += [f"- `{c['id']}` [{c['column']}{', started' if c['started'] else ''}] {c['title']}" for c in cards]
else:
    md.append("The board is empty.")
(out / "inventory.md").write_text("\n".join(md) + "\n", encoding="utf-8")

verdict(True, f"{len(entries)} document(s), {sum(len(e.get('sections', [])) for e in entries)} section(s); "
              f"{len(wfs)} workflow(s); {len(cards)} card(s) already on the board",
        detail={"documents": [e["path"] for e in entries]},
        artifacts={"inventory": str(out / "inventory.json"), "inventory_md": str(out / "inventory.md")},
        vars={"doc_count": len(entries)})
