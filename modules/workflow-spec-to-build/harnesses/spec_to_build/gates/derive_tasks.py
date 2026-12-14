# /// script
# requires-python = ">=3.12"
# ///
"""Load, validate and persist the test designer's task decomposition, and
derive the per-surface test commands from build_status.json.

Nothing is DERIVED about the work here — the decomposition belongs to the test
designer, the one agent that reads every doc in full. This gate only reads the
agent's manifest, drops test paths that point at files which were never
written, and writes the canonical ``tasks.json`` the implement loop iterates.
(An earlier version guessed features with an ``F\\d+`` regex and collapsed six
features into one "misc" task. Never again.)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, derive_test_commands, load_build_commands, log, read_json, verdict  # noqa: E402

ctx = context()
run_dir = Path(ctx["run_dir"])
roots = [Path(ctx["workspace"]), *(Path(r) for r in ctx.get("repos", []))]

designer = artifact_path(ctx, "designer_tasks")
data = read_json(designer)
if data is None:
    verdict(False, f"test designer wrote no task manifest at {designer} — the pipeline cannot decompose the work without the agent's own decomposition")
raw_tasks = data.get("tasks") if isinstance(data, dict) else data
if not isinstance(raw_tasks, list) or not raw_tasks:
    verdict(False, f"task manifest at {designer} lists no tasks")


def resolve(raw: str) -> str | None:
    c = Path(raw)
    if c.is_absolute():
        return str(c.resolve()) if c.exists() else None
    for root in roots:
        if (root / c).exists():
            return str((root / c).resolve())
    return None


tasks: list[dict] = []
dropped: list[str] = []
for i, raw in enumerate(raw_tasks):
    if not isinstance(raw, dict):
        continue
    tid = str(raw.get("id") or f"task-{i + 1}").strip()
    paths = []
    for p in raw.get("test_paths", []) or []:
        r = resolve(str(p))
        (paths.append(r) if r else dropped.append(f"{tid}: {p}"))
    tasks.append(
        {
            "id": tid,
            "title": str(raw.get("title") or tid).strip(),
            "intent": str(raw.get("intent") or "").strip(),
            "doc_refs": [str(p) for p in raw.get("doc_refs", [])] or list(ctx.get("doc_paths", [])),
            "repos": [str(r) for r in raw.get("repos", []) if r],
            "test_paths": paths,
        }
    )
if dropped:
    log(f"WARNING: {len(dropped)} manifest test path(s) do not exist and were dropped: " + "; ".join(dropped[:10]))

tasks_out = run_dir / "tasks.json"
tasks_out.write_text(json.dumps({"tasks": tasks}, indent=2), encoding="utf-8")

# Per-surface test commands, cached for every later floor run.
commands = derive_test_commands(load_build_commands(artifact_path(ctx, "build_status")))
tc_out = run_dir / "test_commands.json"
tc_out.write_text(json.dumps({"repos": commands}, indent=2), encoding="utf-8")
ungated = [c["repo"] for c in commands if not c["test_command"]]

# Which post-implementation test designers apply: a mobile surface (declared
# kind, or recognised from its toolchain / project files) gets the mobile UI test
# designer; any surface with an e2e command gets the Playwright one.
raw_surfaces = load_build_commands(artifact_path(ctx, "build_status"))
MOBILE_KINDS = {"mobile", "ios", "android", "flutter", "react-native", "react_native"}
MOBILE_TOOLS = {"flutter", "dart", "xcodebuild", "pod", "expo", "react-native"}


def _is_mobile(s: dict) -> bool:
    if str(s.get("kind", "")).lower() in MOBILE_KINDS:
        return True
    for tok in s.get("build_command") or []:
        if str(tok).lower().replace("\\", "/").split("/")[-1].split(".")[0] in MOBILE_TOOLS:
            return True
    cwd = Path(str(s.get("cwd") or ""))
    if not str(s.get("cwd") or "") or not cwd.is_dir():
        return False
    if (cwd / "pubspec.yaml").exists() or (cwd / "ios").is_dir() and (cwd / "android").is_dir():
        return True
    if any(cwd.glob("*.xcodeproj")) or (cwd / "app" / "src" / "main" / "AndroidManifest.xml").exists():
        return True
    pkg = cwd / "package.json"
    if pkg.exists():
        try:
            text = pkg.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return '"react-native"' in text or '"expo"' in text
    return False


has_mobile = any(_is_mobile(s) for s in raw_surfaces)
has_web = any(c["e2e_command"] for c in commands) or any(str(s.get("kind", "")).lower() in ("web", "frontend") for s in raw_surfaces)

verdict(
    True,
    f"{len(tasks)} task(s): " + ", ".join(t["id"] for t in tasks[:12]) + (f"; {len(ungated)} surface(s) with no test command" if ungated else ""),
    detail={"tasks": [t["id"] for t in tasks], "dropped_test_paths": dropped, "ungated_surfaces": ungated},
    artifacts={"tasks": str(tasks_out), "test_commands": str(tc_out)},
    vars={"task_count": len(tasks), "has_mobile": has_mobile, "has_web": has_web},
)
