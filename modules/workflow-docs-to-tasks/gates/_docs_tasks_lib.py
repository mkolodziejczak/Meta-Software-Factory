"""Shared helpers for the Docs to tasks gates (inventory, validation, install).

The board's rules (what a valid split is, how it merges onto the board) live in the module's
engine code, ``modules/workflow-docs-to-tasks/engine/board.py`` (standard library only), so the
gates and the board API apply exactly the same rules. This file finds and loads it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

MODULE_ID = "workflow-docs-to-tasks"
PIPELINE_ID = "docs_to_tasks"
OUT = "docs_to_tasks"  # folder in the run directory


def factory_root() -> Path:
    env = os.environ.get("FACTORY_ROOT")
    return Path(env).resolve() if env else Path(__file__).resolve().parent.parent


def _board_file() -> Path:
    here = Path(__file__).resolve().parent
    for cand in (factory_root() / "modules" / MODULE_ID / "engine" / "board.py",
                 here.parent / "modules" / MODULE_ID / "engine" / "board.py",
                 here.parent / "engine" / "board.py"):  # the catalog's own layout
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"board.py of module {MODULE_ID} not found next to {here}")


def board_lib() -> Any:
    name = "_docs_tasks_board"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _board_file())
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[name] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def out_dir(ctx: dict[str, Any]) -> Path:
    return Path(ctx["run_dir"]) / OUT


def docs_root(ctx: dict[str, Any]) -> Path | None:
    raw = (ctx.get("inputs") or {}).get("docs_path")
    if not raw:
        return None
    p = Path(str(raw))
    if not p.is_absolute():
        p = Path(ctx.get("workspace") or ".") / p
    return p


def bases(ctx: dict[str, Any]) -> list[Path]:
    """Where a doc reference may be relative to: the workspace, the docs folder (or the doc's folder),
    and the folder that holds the factory (several workspaces)."""
    out = [Path(ctx.get("workspace") or ".")]
    d = docs_root(ctx)
    if d is not None:
        out.append(d if d.is_dir() else d.parent)
    out.append(factory_root().parent)
    return out


def doc_files(ctx: dict[str, Any]) -> list[str]:
    docs = [str(p) for p in ctx.get("doc_paths") or []]
    if docs:
        return docs
    d = docs_root(ctx)
    if d is None or not d.exists():
        return []
    if d.is_file():
        return [str(d)]
    return sorted(str(f) for f in d.rglob("*") if f.is_file() and f.suffix.lower() in (".md", ".txt", ".rst", ".adoc"))


HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def headings(text: str) -> list[dict[str, Any]]:
    out = []
    lines = text.splitlines()
    in_code = False
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = HEADING.match(line)
        if m:
            out.append({"level": len(m.group(1)), "title": m.group(2).strip(), "line": i + 1})
        elif i > 0 and re.fullmatch(r"(=+|-+)\s*", line) and lines[i - 1].strip() and len(line.strip()) >= 3 and not lines[i - 1].startswith(("#", "-", "*")):
            out.append({"level": 1 if line.startswith("=") else 2, "title": lines[i - 1].strip(), "line": i})
    return out


def _yaml_fields(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        import yaml  # noqa: PLC0415 — the engine's interpreter has it; fall back to a line scan

        data = yaml.safe_load(text) or {}
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        out: dict[str, Any] = {}
        for line in text.splitlines():
            m = re.match(r"^(id|name|description|default_team):\s*(.*)$", line)
            if m and m.group(1) not in out:
                out[m.group(1)] = m.group(2).strip().strip("\"'>-")
        return out


def workflows() -> list[dict[str, str]]:
    """The factory's workflows a card can be started with: its processes, then its pipelines
    (not this one, nor the factory's own setup pipelines)."""
    root = factory_root()
    out = []
    for kind, folder, fname in (("process", "processes", "process.yaml"), ("pipeline", "harnesses", "harness.yaml")):
        base = root / folder
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            f = d / fname
            if not f.is_file() or d.name in (PIPELINE_ID,):
                continue
            data = _yaml_fields(f)
            wid = str(data.get("id") or d.name)
            if kind == "pipeline" and wid in ("configure", "explore", "scaffold", "retro"):
                continue
            desc = " ".join(str(data.get("description") or "").split())
            out.append({"id": wid, "kind": kind, "name": str(data.get("name") or wid), "description": desc[:300]})
    return out
