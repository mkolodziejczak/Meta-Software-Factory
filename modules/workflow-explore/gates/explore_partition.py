# /// script
# requires-python = ">=3.12"
# ///
"""Explore, step 2: split the code into partitions one analyst can cover.

Deterministic, no model. Per repository: directories are sized by file count times a
per-depth token cost; a directory too big for one analyst is split into its subdirectories (up
to three levels); then first-fit-decreasing bin packing groups directories into partitions under
the depth's budget. Partitions never cross repositories. When there would be more partitions
than the depth allows, the budget grows until they fit (an oversized single directory still gets
a partition of its own).

Writes ``explore/partitions.json``: ``{"items": [{id, repo, repo_path, directories, file_count,
estimated_tokens, line_budget, languages}], ...}``. In ``directories``, ``.`` means the files at
the repository root and ``dir/*`` the files directly in ``dir`` (not its subdirectories).
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402
from _explore_lib import (  # noqa: E402
    MAX_PARTITIONS, PARTITION_BUDGET, TOKENS_PER_FILE, factory_root, list_files, read_json,
    write_json,
)

MAX_SPLIT_DEPTH = 3


def units_for(files: list[str], per_file: int, budget: int) -> list[tuple[str, list[str]]]:
    """(directory label, files) units, splitting oversized directories into their children."""
    out: list[tuple[str, list[str]]] = []

    def visit(prefix: str, members: list[str], level: int) -> None:
        # members are paths relative to the repository
        if len(members) * per_file <= budget or level >= MAX_SPLIT_DEPTH:
            out.append((prefix, members))
            return
        cut = len(prefix) + 1
        direct = [f for f in members if "/" not in f[cut:]]
        children: dict[str, list[str]] = {}
        for f in members:
            rest = f[cut:]
            if "/" in rest:
                children.setdefault(prefix + "/" + rest.split("/", 1)[0], []).append(f)
        if not children:
            out.append((prefix, members))
            return
        if direct:
            out.append((prefix + "/*", direct))
        for child, cf in sorted(children.items()):
            visit(child, cf, level + 1)

    root_files = [f for f in files if "/" not in f]
    if root_files:
        out.append((".", root_files))
    tops: dict[str, list[str]] = {}
    for f in files:
        if "/" in f:
            tops.setdefault(f.split("/", 1)[0], []).append(f)
    for top, members in sorted(tops.items()):
        visit(top, members, 1)
    return out


def pack(units: list[tuple[str, list[str]]], per_file: int, budget: int) -> list[dict]:
    items = sorted(units, key=lambda u: len(u[1]), reverse=True)
    bins: list[dict] = []
    for label, members in items:
        tokens = len(members) * per_file
        target = None
        if tokens <= budget:
            target = next((b for b in bins if b["estimated_tokens"] + tokens <= budget), None)
        if target is None:
            target = {"directories": [], "files": [], "estimated_tokens": 0}
            bins.append(target)
        target["directories"].append(label)
        target["files"].extend(members)
        target["estimated_tokens"] += tokens
    return bins


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9._-]+", "-", text.lower().replace("/*", "").replace("/", "-")).strip("-.")
    return s or "root"


def name_for(dirs: list[str]) -> str:
    names = ["root" if d == "." else slug(d) for d in dirs]
    return "-".join(names) if len(names) <= 3 else f"misc-{len(names)}dirs"


ctx = context()
inputs = ctx.get("inputs") or {}
run_dir = Path(ctx["run_dir"])
scan = read_json(run_dir / "explore" / "scan.json")
if not isinstance(scan, dict) or not scan.get("repos"):
    verdict(False, "explore/scan.json is missing: the scan gate must run first")
depth = scan.get("depth") if scan.get("depth") in TOKENS_PER_FILE else "standard"
per_file = TOKENS_PER_FILE[depth]
base_budget = PARTITION_BUDGET[depth]
limit = MAX_PARTITIONS[depth]

repo_units = []
for r in scan["repos"]:
    root = Path(r["abs_path"])
    files = list_files(root, ignore=factory_root())
    if files:
        repo_units.append((r, files))

budget = base_budget
for _ in range(12):
    raw = []
    for r, files in repo_units:
        for b in pack(units_for(files, per_file, budget), per_file, budget):
            raw.append((r, b))
    if len(raw) <= limit:
        break
    budget = int(budget * 1.5)

multi = len(repo_units) > 1
seen: dict[str, int] = {}
partitions = []
for r, b in raw:
    base = (slug(r["id"]) + "-" if multi else "") + name_for(sorted(b["directories"]))
    base = base[:60]
    seen[base] = seen.get(base, 0) + 1
    pid = base if seen[base] == 1 else f"{base}-{seen[base]}"
    langs = Counter((Path(f).suffix.lower() or Path(f).name) for f in b["files"])
    partitions.append({
        "id": pid,
        "title": f"{r['id']}: {', '.join(sorted(b['directories'])[:6])}" + (" …" if len(b["directories"]) > 6 else ""),
        "repo": r["id"],
        "repo_path": r["abs_path"],
        "directories": sorted(b["directories"]),
        "file_count": len(b["files"]),
        "estimated_tokens": b["estimated_tokens"],
        "line_budget": int(max(budget, b["estimated_tokens"]) * 0.8 / 5),
        "languages": dict(langs.most_common(6)),
    })

ids = [p["id"] for p in partitions]
if len(ids) != len(set(ids)):
    verdict(False, f"partition id collision: {ids}")
if not partitions:
    verdict(False, "no partitions: the scan found no files to analyse")

out = run_dir / "explore" / "partitions.json"
write_json(out, {"depth": depth, "mode": inputs.get("mode") or "general", "budget_tokens": budget,
                 "tokens_per_file": per_file, "items": partitions})
verdict(
    True,
    f"{len(partitions)} partitions (budget {budget:,} tokens each, depth {depth})",
    detail={"partitions": [{k: p[k] for k in ("id", "file_count", "estimated_tokens", "directories")} for p in partitions]},
    artifacts={"partitions": str(out)},
    vars={"explore_partition_count": len(partitions)},
)
