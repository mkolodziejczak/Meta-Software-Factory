"""What a profile will produce, and what a module does, in the words people use.

``preview(profile)`` assembles the profile's modules into a temporary folder (the library,
rules, gates, inserts and templates; no kernel copy, no studio build, no validation) and reads
back the workflows with their steps and the checks that land on each step, the teams and roles,
rules, check scripts and kernel features. Results are cached by profile and catalog state.

``effects(module)`` describes what a module does to a factory: the content it brings and
where its inserts land ("runs build_floor.py after the setup step of every workflow").
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

import yaml

_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
_cache_lock = threading.Lock()
_kernel_count: dict[str, int] = {}


_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_index_cache: dict[str, Any] = {}


def _load(p: Path) -> dict[str, Any]:
    try:
        return yaml.load(p.read_text(encoding="utf-8"), Loader=_Loader) or {}  # noqa: S506 — a safe loader
    except (OSError, yaml.YAMLError):
        return {}


def first_heading(p: Path) -> str:
    try:
        for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.strip():
                return ln.lstrip("# ").strip()
    except OSError:
        pass
    return p.stem


def check_label(script: str) -> str:
    """A check script as people call it ("build_floor.py" -> "Builds"), via the kernel's words when available."""
    cid = Path(script).stem
    try:
        from swarm import insights as ins  # noqa: PLC0415

        fn = getattr(ins, "check_label", None)
    except ImportError:
        fn = None
    if fn:
        return fn(cid)
    words = cid.replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def catalog_stamp(root: Path) -> str:
    """Changes whenever any catalog file changes (newest mtime and file count)."""
    newest, n = 0.0, 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules", ".pytest_cache")]
        for f in files:
            try:
                newest = max(newest, os.stat(os.path.join(dirpath, f)).st_mtime)
            except OSError:
                continue
            n += 1
    return f"{newest:.3f}-{n}"


def kernel_file_count() -> int:
    from msf.assemble import KERNEL_SKIP_DIRS, KERNEL_SKIP_FILES, KERNEL_SKIP_TOP, kernel_dir  # noqa: PLC0415
    from msf.catalog import walk_files  # noqa: PLC0415

    k = kernel_dir()
    if "n" in _kernel_count:
        return _kernel_count["n"]
    n = 0
    for top in k.iterdir():
        if top.name in KERNEL_SKIP_TOP or top.name in KERNEL_SKIP_DIRS or top.name.startswith("."):
            continue
        if top.is_file():
            n += top.name not in KERNEL_SKIP_FILES and top.name != "README.md"
        else:
            n += sum(1 for p in walk_files(top, tuple(KERNEL_SKIP_DIRS)) if p.name not in KERNEL_SKIP_FILES)
    _kernel_count["n"] = n
    return n


# ---------------------------------------------------------------------------
# Catalog index: names of every workflow, pipeline and team, for sentences
# ---------------------------------------------------------------------------


def index(catalog) -> dict[str, dict[str, dict[str, str]]]:
    stamp = f"{catalog.root}|{catalog_stamp(catalog.root)}"
    if _index_cache.get("stamp") == stamp:
        return _index_cache["idx"]
    idx = _index(catalog)
    _index_cache.update(stamp=stamp, idx=idx)
    return idx


def _index(catalog) -> dict[str, dict[str, dict[str, str]]]:
    idx: dict[str, dict[str, dict[str, str]]] = {"process": {}, "harness": {}, "team": {}}
    files = {"process": ("processes", "process.yaml"), "harness": ("harnesses", "harness.yaml"), "team": ("teams", "team.yaml")}
    for m in catalog.modules.values():
        for kind, (folder, fname) in files.items():
            d = m.dir / folder
            if not d.is_dir():
                continue
            for sub in sorted(d.iterdir()):
                f = sub / fname
                if f.is_file():
                    data = _load(f)
                    idx[kind][sub.name] = {"name": str(data.get("name") or sub.name), "module": m.id}
    return idx


def _target_words(into: str, idx) -> str:
    kind, _, pat = into.partition(":")
    if pat in ("", "*"):
        return {"process": "every workflow", "harness": "every pipeline", "team": "every team"}[kind]
    if "*" in pat:
        return {"process": "every workflow", "harness": "every pipeline", "team": "every team"}[kind] + f" matching {pat}"
    name = (idx.get(kind, {}).get(pat) or {}).get("name") or pat
    return {"process": f"the {name} workflow", "harness": f"the {name} pipeline", "team": f"the {name}"}[kind] if kind != "team" or name.lower().endswith("team") else f"the {name} team"


def _steps_words(steps: list[str]) -> str:
    names = [s.replace("*", "…") for s in steps]
    if len(names) == 1:
        return f"the {names[0]} step"
    return "the " + ", ".join(names[:-1]) + f" and {names[-1]} steps"


def _quote(s: str, n: int = 160) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def describe_insert(ins, idx) -> dict[str, Any]:
    """One insert as a sentence."""
    where = _target_words(ins.into, idx)
    soft = " (where it exists)" if ins.optional else ""
    if ins.add_check is not None:
        text = f"Runs {ins.add_check} after {_steps_words(ins.to_steps)} of {where}"
        return {"kind": "check", "text": text, "check": ins.add_check, "label": check_label(ins.add_check)}
    if ins.step is not None:
        anchor = ins.after or ins.before
        title = ins.step.get("title") or ins.step.get("id")
        return {"kind": "step", "text": f"Adds the step “{title}” {'after' if ins.after else 'before'} the {anchor} step of {where}{soft}"}
    if ins.phase is not None:
        anchor = ins.after or ins.before
        title = ins.phase.get("label") or ins.phase.get("id")
        return {"kind": "step", "text": f"Adds the step “{title}” {'after' if ins.after else 'before'} the {anchor} step of {where}{soft}"}
    if ins.add_rule is not None:
        return {"kind": "rule", "text": f"Adds the ground rule “{_quote(ins.add_rule)}” to {where}"}
    if ins.add_role is not None:
        label = ins.add_role.get("label") or ins.add_role.get("id")
        return {"kind": "role", "text": f"Adds the role {label} to {where}" + (f": {_quote(ins.add_role.get('description', ''), 120)}" if ins.add_role.get("description") else "")}
    return {"kind": "other", "text": f"Changes {where}"}


FEATURE_WORDS = {"standing_agents": "Standing agents", "backlog": "Backlog", "schedules": "Schedules", "slack": "Slack", "connectors": "Connectors",
                 "chat": "Ask the team (chat)", "recipes": "One-click launches"}


def effects(mod, catalog, idx=None) -> list[dict[str, Any]]:
    """What a module does to a factory, sentence by sentence."""
    idx = idx or index(catalog)
    d = mod.dir
    out: list[dict[str, Any]] = []
    for t in sorted((d / "teams").glob("*/team.yaml")) if (d / "teams").is_dir() else []:
        data = _load(t)
        roles = [r.get("label") or r.get("id") for r in data.get("roles") or []]
        out.append({"kind": "team", "text": f"Adds the team “{data.get('name') or t.parent.name}” with the roles {', '.join(roles)}" if roles else f"Adds the team “{data.get('name') or t.parent.name}”"})
    for p in sorted((d / "processes").glob("*/process.yaml")) if (d / "processes").is_dir() else []:
        data = _load(p)
        steps = [s.get("title") or s.get("id") for s in data.get("steps") or []]
        out.append({"kind": "workflow", "text": f"Adds the workflow “{data.get('name') or p.parent.name}”: " + " → ".join(steps)})
    for h in sorted((d / "harnesses").glob("*/harness.yaml")) if (d / "harnesses").is_dir() else []:
        data = _load(h)
        phases = data.get("phases") or []
        gates = sum(1 for ph in _flat(phases) if ph.get("type") == "gate")
        out.append({"kind": "workflow", "text": f"Adds the pipeline “{data.get('name') or h.parent.name}”: {len(phases)} steps, {gates} of them checks"})
    for r in sorted((d / "recipes").glob("*.yaml")) if (d / "recipes").is_dir() else []:
        data = _load(r)
        out.append({"kind": "launch", "text": f"Adds the one-click launch “{data.get('name') or r.stem}”"})
    for a in sorted((d / "agents").glob("*/agent.yaml")) if (d / "agents").is_dir() else []:
        data = _load(a)
        out.append({"kind": "agent", "text": f"Adds the standing agent “{data.get('name') or a.parent.name}”"})
    for r in sorted((d / "rules").glob("*.md")) if (d / "rules").is_dir() else []:
        out.append({"kind": "rule", "text": f"Adds the rule “{first_heading(r)}” ({r.name}), which every agent reads"})
    gates = sorted(p.name for p in (d / "gates").glob("*.py") if not p.name.startswith("_")) if (d / "gates").is_dir() else []
    if gates:
        out.append({"kind": "check", "text": "Provides the check scripts " + ", ".join(gates)})
    for s in sorted((d / "skills").iterdir()) if (d / "skills").is_dir() else []:
        if s.is_dir():
            out.append({"kind": "skill", "text": f"Adds the interactive skill {s.name}, for plain coding-agent sessions"})
    for k in sorted((d / "knowledge").iterdir()) if (d / "knowledge").is_dir() else []:
        out.append({"kind": "knowledge", "text": f"Seeds knowledge/{k.name}"})
    if (d / "templates").is_dir():
        for t in sorted(p for p in (d / "templates").rglob("*") if p.is_file()):
            rel = t.relative_to(d / "templates").as_posix().removesuffix(".j2")
            out.append({"kind": "template", "text": f"Writes {rel} from the profile and its answers"})
    for ins in mod.spec.inserts:
        out.append(describe_insert(ins, idx))
    for f in mod.spec.kernel_features:
        out.append({"kind": "feature", "text": f"Switches on {FEATURE_WORDS.get(f, f)} in the factory app"})
    if mod.spec.python_dependencies:
        out.append({"kind": "engine", "text": "Adds Python packages to the factory's engine: " + ", ".join(mod.spec.python_dependencies)})
    if (d / "engine" / "__init__.py").exists():
        out.append({"kind": "engine", "text": f"Adds engine code: its own API under /api/m/{mod.id}/ and commands for agents"})
    if (d / "ui").is_dir():
        out.append({"kind": "ui", "text": "Adds pages or panels to the factory app"})
    return out


def _flat(phases: list[dict[str, Any]], depth: int = 0) -> list[dict[str, Any]]:
    out = []
    for ph in phases or []:
        out.append({**ph, "_depth": depth})
        if isinstance(ph.get("body"), list):
            out.extend(_flat(ph["body"], depth + 1))
    return out


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------


def _key(profile: dict[str, Any], stamp: str) -> str:
    return hashlib.sha256((json.dumps(profile, sort_keys=True, default=str) + stamp).encode()).hexdigest()[:24]


def preview(profile_data: dict[str, Any], catalog=None) -> dict[str, Any]:
    from msf.catalog import Catalog, CatalogError  # noqa: PLC0415
    from msf.model import Profile  # noqa: PLC0415

    try:
        prof = Profile.model_validate(profile_data)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": _short(exc), "warnings": []}
    catalog = catalog or Catalog.load()
    key = _key(prof.model_dump(mode="json"), catalog_stamp(catalog.root) + str(catalog.root))
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return {**_cache[key], "cached": True}
    try:
        result = _preview(prof, catalog)
    except CatalogError as exc:
        result = {"ok": False, "error": str(exc), "warnings": []}
    except Exception as exc:  # noqa: BLE001 — generation errors are shown, not raised
        result = {"ok": False, "error": _short(exc), "warnings": []}
    result["key"] = key
    with _cache_lock:
        _cache[key] = result
        while len(_cache) > 64:
            _cache.popitem(last=False)
    return {**result, "cached": False}


def _short(exc: Exception) -> str:
    s = str(exc)
    return s if len(s) < 600 else s[:600] + "…"


def _preview(prof, catalog) -> dict[str, Any]:
    from msf.assemble import Assembler, answers_for  # noqa: PLC0415
    from msf.inserts import apply as apply_insert  # noqa: PLC0415

    tmp = Path(tempfile.mkdtemp(prefix="msf-preview-"))
    out = tmp / "f"
    try:
        a = Assembler(prof, catalog, out)
        out.mkdir(parents=True)
        a.modules = catalog.resolve(prof)
        a.answers = {m.id: answers_for(m, prof) for m in a.modules}
        for m in a.modules:
            a._module(m)  # noqa: SLF001 — the generator's own placement, minus the kernel
        idx = index(catalog)
        unused: list[tuple[Any, Any]] = []
        step_by: dict[str, str] = {}
        role_by: dict[str, str] = {}
        check_by: dict[str, list[str]] = {}
        rules_by: list[dict[str, str]] = []
        for m in a.modules:
            for ins in m.spec.inserts:
                changed = apply_insert(out, m.id, ins)
                if not changed:
                    unused.append((m, ins))
                    continue
                if ins.step is not None:
                    step_by[ins.step.get("id")] = m.id
                if ins.phase is not None:
                    step_by[ins.phase.get("id")] = m.id
                if ins.add_role is not None:
                    role_by[ins.add_role.get("id")] = m.id
                if ins.add_check is not None:
                    check_by.setdefault(ins.add_check, []).append(m.id)
                if ins.add_rule is not None:
                    rules_by.append({"text": ins.add_rule, "module": m.id, "where": _target_words(ins.into, idx)})
        for m in a.modules:
            a._templates(m)  # noqa: SLF001
        titles = {m.id: m.spec.title for m in a.modules}
        gate_origin = {rel.split("/", 1)[1]: origin.split(":")[1] for rel, origin in a.origins.items() if rel.startswith("gates/") and origin.startswith("module:")}

        def check(script: str, *, scope: str = "") -> dict[str, Any]:
            mods = check_by.get(script, [])
            return {"script": script, "label": check_label(script), "module": mods[0] if mods else gate_origin.get(script), "module_title": titles.get(mods[0]) if mods else None}

        workflows = []
        for p in sorted((out / "processes").glob("*/process.yaml")):
            data = _load(p)
            steps = []
            for s in data.get("steps") or []:
                checks = s.get("check") or []
                checks = [checks] if isinstance(checks, str) else checks
                flow = "only_if" if s.get("only_if") else "for_each" if s.get("for_each") else "repeat_until" if s.get("repeat_until") else None
                steps.append({"id": s.get("id"), "title": s.get("title") or s.get("id"), "assign": s.get("assign"), "flow": flow,
                              "checks": [check(c) for c in checks], "added_by": step_by.get(s.get("id"))})
            workflows.append({"id": p.parent.name, "kind": "workflow", "name": data.get("name") or p.parent.name, "description": data.get("description") or "",
                              "icon": data.get("icon") or "", "team": data.get("default_team"), "steps": steps, "rules": len(data.get("rules") or []),
                              "module": a.origins.get(f"processes/{p.parent.name}/process.yaml", "::").split(":")[1]})
        for h in sorted((out / "harnesses").glob("*/harness.yaml")):
            data = _load(h)
            agents = data.get("agents") or {}
            steps = []
            for ph in data.get("phases") or []:
                kind = ph.get("type", "agent")
                inner = _flat(ph.get("body") or [], 1)
                label = ph.get("label") or (agents.get(ph.get("agent")) or {}).get("label") or ph.get("id")
                item = {"id": ph.get("id"), "title": label, "type": kind, "added_by": step_by.get(ph.get("id")), "checks": [], "inner": len(inner)}
                if kind == "gate":
                    script = Path(str(ph.get("run") or "")).name
                    item["check"] = check(script) if script else None
                for sub in inner:  # checks inside loops count on the loop's step
                    if sub.get("type") == "gate" and sub.get("run"):
                        item["checks"].append(check(Path(str(sub["run"])).name))
                steps.append(item)
            workflows.append({"id": h.parent.name, "kind": "pipeline", "name": data.get("name") or h.parent.name, "description": data.get("description") or "",
                              "icon": data.get("icon") or "", "steps": steps,
                              "module": a.origins.get(f"harnesses/{h.parent.name}/harness.yaml", "::").split(":")[1]})
        teams = []
        for t in sorted((out / "teams").glob("*/team.yaml")):
            data = _load(t)
            teams.append({"id": t.parent.name, "name": data.get("name") or t.parent.name, "description": data.get("description") or "",
                          "roles": [{"id": r.get("id"), "label": r.get("label") or r.get("id"), "description": r.get("description") or "", "added_by": role_by.get(r.get("id"))}
                                    for r in data.get("roles") or []]})
        rules = [{"file": r.name, "title": first_heading(r), "module": a.origins.get(f"rules/{r.name}", "::").split(":")[1] if a.origins.get(f"rules/{r.name}", "").startswith("module:") else None}
                 for r in sorted((out / "rules").glob("*.md"))]
        gates = [check(g.name) for g in sorted((out / "gates").glob("*.py")) if not g.name.startswith("_")]
        features: list[str] = []
        for m in a.modules:
            for f in m.spec.kernel_features:
                if f not in features:
                    features.append(f)
        warnings = _warnings(prof, a.modules, unused, workflows, idx)
        files = sum(1 for p in out.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        return {
            "ok": True,
            "modules": [{"id": m.id, "title": m.spec.title, "category": m.spec.category, "version": m.spec.version} for m in a.modules],
            "workflows": workflows, "teams": teams, "rules": rules, "ground_rules": rules_by, "gates": gates,
            "features": [{"id": f, "label": FEATURE_WORDS.get(f, f)} for f in features],
            "recipes": [(_load(r).get("name") or r.stem) for r in sorted((out / "recipes").glob("*.yaml"))],
            "skills": sorted(s.name for s in (out / "skills").iterdir() if s.is_dir()) if (out / "skills").is_dir() else [],
            "file_count": files + kernel_file_count() + 5,  # + factory.yaml, lock, readme, .gitignore, studio registry
            "warnings": warnings,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _warnings(prof, modules, unused, workflows, idx) -> list[str]:
    w: list[str] = []
    titles = {m.id: m.spec.title for m in modules}
    if not prof.workspaces:
        w.append("No workspace yet: add the folder (or folders) the factory works in.")
    for ws in prof.workspaces:
        if not ws.shape:
            w.append(f"Workspace “{ws.id}” has no shape: shape rules and checks will not apply to it.")
        if not ws.stack:
            w.append(f"Workspace “{ws.id}” has no stack: no stack standards or lint checks for it.")
    if not any(x["kind"] == "workflow" for x in workflows):
        w.append("No team workflow chosen (TDD, Implement first, Issue SDLC …): the team has no step-by-step way of working.")
    has_process = any(x["kind"] == "workflow" for x in workflows)
    for m, ins in unused:
        if not has_process and ins.into.startswith("process:"):
            continue  # said once above: there is no workflow for it to land in
        if ins.add_check is not None:
            w.append(f"{titles[m.id]}: its check {ins.add_check} lands on no step ({_steps_words(ins.to_steps)} of {_target_words(ins.into, idx)}), so it will not run.")
        elif ins.step is not None or ins.phase is not None:
            if not ins.optional:
                continue
            anchor = ins.after or ins.before
            target = _target_words(ins.into, idx)
            title = (ins.step or ins.phase or {}).get("title") or (ins.step or ins.phase or {}).get("label") or (ins.step or ins.phase or {}).get("id")
            w.append(f"{titles[m.id]}: “{title}” needs a {anchor} step in {target}; none of the chosen workflows has one.")
    if prof.coding_agents.default and prof.coding_agents.default not in prof.coding_agents.allowed:
        w.append(f"The default coding agent {prof.coding_agents.default} is not among the allowed ones.")
    return w
