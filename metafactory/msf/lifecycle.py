"""Upgrade and harvest: how improvements flow between the metafactory and its factories.

**Upgrade** (metafactory -> factory). A factory keeps its own git repository with two branches
(see gitops.py): ``upstream`` = exactly what was generated, ``main`` = the factory as used. To
upgrade, the factory's profile is generated again from the current kernel and catalog, committed
onto ``upstream``, and merged into ``main``. Git's three-way merge keeps local specialisations
and brings in everything new; real conflicts are reported (and the merge undone), or resolved
in favour of one side when asked.

**Harvest** (factory -> metafactory). ``upstream..main`` is everything the factory changed
locally. Each changed file is traced through ``factory.lock`` to where it came from (a kernel
file, a module file, a template, generated) and classified. Mappable changes are applied to the
catalog on a new branch in a separate worktree (``.msf/harvest/<name>``), with three-way merges
against the catalog's current version and the touched modules' versions bumped, so nothing in
the user's own checkout changes.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from msf import gitops, studio
from msf.assemble import assemble
from msf.catalog import Catalog, repo_root
from msf.model import Profile

SKIP_HARVEST_PREFIXES = ("knowledge/", "runs/", "factory.lock", "changelog.jsonl", "studio/dist/")


def rmtree(path: Path) -> None:
    def onexc(func, p, _exc):  # git objects are read-only on Windows
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onexc=onexc)


def _lock(factory: Path) -> dict[str, Any]:
    return json.loads((factory / "factory.lock").read_text(encoding="utf-8"))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _changelog(factory: Path, entry: dict[str, Any]) -> None:
    with (factory / "changelog.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": _now(), **entry}) + "\n")


def drift(factory: Path, catalog: Catalog | None = None) -> dict[str, Any]:
    """How far a factory is behind the current kernel and catalog."""
    from msf.assemble import kernel_version  # noqa: PLC0415

    cat = catalog or Catalog.load()
    lock = _lock(factory)
    k = kernel_version()
    modules = []
    for m in lock["modules"]:
        cur = cat.modules.get(m["id"])
        if cur is None:
            modules.append({**m, "status": "removed from catalog"})
        elif cur.content_hash() != m.get("hash"):
            modules.append({**m, "status": "changed", "catalog_version": cur.spec.version})
    return {
        "kernel": {"factory": lock["kernel"], "current": k, "behind": lock["kernel"].get("hash") != k["hash"]},
        "modules": modules,
        "behind": lock["kernel"].get("hash") != k["hash"] or bool(modules),
    }


def upgrade(factory: Path, *, dry_run: bool = False, prefer: str | None = None, rebuild: bool = True, catalog: Catalog | None = None, log=print) -> dict[str, Any]:
    factory = factory.resolve()
    if not gitops.is_repo(factory):
        return {"status": "error", "error": "the factory has no git repository of its own (generated with init_git=False?)"}
    lock = _lock(factory)
    profile = Profile.model_validate(lock["profile"])
    catalog = catalog or Catalog.load()
    d = drift(factory, catalog)
    if not d["behind"]:
        return {"status": "up-to-date", "drift": d}
    if dry_run:
        return {"status": "dry-run", "drift": d}
    res = _regenerate(factory, profile, catalog, event="upgrade", prefer=prefer, rebuild=rebuild, log=log)
    return {**res, "drift": d}


def _regenerate(factory: Path, profile: Profile, catalog: Catalog, *, event: str, prefer: str | None, rebuild: bool, log=print,
                extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Generate `profile` onto the factory's `upstream` branch and merge it into `main` (three-way:
    local changes kept). Shared by upgrade (same profile, newer catalog) and change (new profile)."""
    branch = gitops.git(factory, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch != "main":
        return {"status": "error", "error": f"the factory is on branch {branch!r}; this works from main"}
    if gitops.commit_all(factory, f"Local changes before {event}"):
        log("committed local changes on main")
    tmp = Path(tempfile.mkdtemp(prefix=f"msf-{event}-"))
    try:
        fresh = tmp / "f"
        log("generating the new version …")
        res = assemble(profile, fresh, catalog)
        gitops.git(factory, "checkout", "-q", "upstream")
        try:
            for p in gitops.git(factory, "ls-files", "-z").split("\0"):
                if p and (factory / p).is_file():
                    (factory / p).unlink()
            for src in fresh.rglob("*"):
                if src.is_file():
                    dst = factory / src.relative_to(fresh)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
            if event == "upgrade":
                message = f"Upgrade: kernel {res.lock.kernel['version']}+{res.lock.kernel['hash']}; " + ", ".join(f"{m['id']} {m['version']}" for m in res.lock.modules)
            else:
                added = (extra or {}).get("added") or []
                removed = (extra or {}).get("removed") or []
                message = "Change modules: " + "; ".join(x for x in (f"added {', '.join(added)}" if added else "", f"removed {', '.join(removed)}" if removed else "") if x) or "Change modules"
            changed = gitops.commit_all(factory, message)
        finally:
            gitops.git(factory, "checkout", "-q", "-f", "main")
        if not changed:
            return {"status": "up-to-date"}
        touched = gitops.git(factory, "diff", "--name-only", "main", "upstream", "--", "studio/", "engine/pyproject.toml", "modules/").split()
        args = ["merge", "--no-edit", "upstream"] + (["-X", "ours" if prefer == "local" else "theirs"] if prefer in ("local", "upstream") else [])
        merged = gitops.git(factory, *args, check=False)
        conflicts = [line.split()[-1] for line in gitops.git(factory, "diff", "--name-only", "--diff-filter=U").splitlines() if line.strip()]
        if conflicts and prefer in ("local", "upstream"):
            conflicts = _settle(factory, prefer)
        if conflicts:
            gitops.git(factory, "merge", "--abort", check=False)
            return {"status": "conflicts", "conflicts": conflicts,
                    "hint": "re-run preferring the factory's local versions or the catalog's, or merge `upstream` into `main` by hand in the factory folder",
                    "detail": merged[-1500:]}
        _changelog(factory, {"event": event, "kernel": res.lock.kernel, "modules": res.lock.modules, **(extra or {})})
        gitops.commit_all(factory, f"Changelog: {event}")
        rebuilt = None
        if rebuild and any(p.startswith("studio/") for p in touched):
            log("rebuilding the studio …")
            try:
                studio.build(factory, log=log)
                rebuilt = True
            except studio.StudioBuildError as exc:
                rebuilt = f"failed: {exc}"
        synced = None
        if "engine/pyproject.toml" in touched and shutil.which("uv"):
            proc = subprocess.run(["uv", "sync", "--quiet"], cwd=factory / "engine", capture_output=True, text=True, check=False)
            synced = proc.returncode == 0
        from msf.generate import record  # noqa: PLC0415

        record(factory, res, None)
        restart = any(p.startswith("modules/") for p in touched) or any(p.startswith("studio/") for p in touched)
        return {"status": "upgraded" if event == "upgrade" else "changed", "studio_rebuilt": rebuilt, "engine_synced": synced,
                "restart_needed": restart}
    finally:
        rmtree(tmp)


def _settle(factory: Path, prefer: str) -> list[str]:
    """Resolve what `-X ours/theirs` cannot: a file deleted on one side and changed on the other
    (a removed module's file the factory edited). Returns what is still unresolved."""
    status = gitops.git(factory, "status", "--porcelain").splitlines()
    for line in status:
        code, path = line[:2], line[3:].strip().strip('"')
        if code not in ("UD", "DU", "UU", "AA", "AU", "UA", "DD"):
            continue
        ours_deleted, theirs_deleted = code in ("DU", "DD"), code in ("UD", "DD")
        keep_side = "--ours" if prefer == "local" else "--theirs"
        deleted_on_kept_side = ours_deleted if prefer == "local" else theirs_deleted
        if deleted_on_kept_side:
            gitops.git(factory, "rm", "-q", "--", path, check=False)
        else:
            gitops.git(factory, "checkout", keep_side, "--", path, check=False)
            gitops.git(factory, "add", "--", path, check=False)
    left = [line.split()[-1] for line in gitops.git(factory, "diff", "--name-only", "--diff-filter=U").splitlines() if line.strip()]
    if not left:
        gitops.git(factory, "commit", "-q", "--no-edit", check=False)
    return left


# ---------------------------------------------------------------------------
# Change modules: add or remove modules of an existing factory
# ---------------------------------------------------------------------------

# Profile fields that select modules, and the id prefix of what they select (see catalog.SELECTORS).
_SELECTOR_FIELDS = {"workflow-": "workflows", "gate-": "gates", "integration-": "integrations", "ux-": "ux", "feature-": "features", "extra-": "extras"}


class ChangeError(Exception):
    pass


def changed_profile(profile: Profile, catalog: Catalog, *, add: list[str] | None = None, remove: list[str] | None = None,
                    answers: dict[str, dict[str, Any]] | None = None) -> Profile:
    """The profile with modules added/removed the way a person would have chosen them in New factory.
    Raises ChangeError with a plain reason when a module is unknown, required by another, or cannot go."""
    data = profile.model_dump(mode="json")
    current = {m.id for m in catalog.resolve(profile)}
    for mid in add or []:
        if mid not in catalog.modules:
            raise ChangeError(f"there is no module {mid!r} in the catalog")
        spec = catalog.get(mid).spec
        if spec.category in ("core", "metafactory"):
            raise ChangeError(f"{mid} is not something a factory adds or removes")
        if mid in data.get("exclude", []):
            data["exclude"].remove(mid)
        if mid in current:
            continue
        if mid == "autonomy-approvals" and not data.get("approvals"):
            data["approvals"] = ["plan", "before-merge"]
            continue
        field = next((f for p, f in _SELECTOR_FIELDS.items() if mid.startswith(p)), None)
        name = mid.split("-", 1)[1] if field else None
        if field and name not in data.get(field, []):
            data.setdefault(field, []).append(name)
        elif not field and mid not in data.get("modules", []):
            data.setdefault("modules", []).append(mid)
    for mid in remove or []:
        if mid not in current:
            raise ChangeError(f"{mid} is not in this factory")
        spec = catalog.get(mid).spec
        if spec.category in ("core", "metafactory"):
            raise ChangeError(f"{mid} is part of every factory and cannot be removed")
        field = next((f for p, f in _SELECTOR_FIELDS.items() if mid.startswith(p)), None)
        name = mid.split("-", 1)[1] if field else None
        removed = False
        if field and name in data.get(field, []):
            data[field].remove(name)
            removed = True
        if mid in data.get("modules", []):
            data["modules"].remove(mid)
            removed = True
        if mid == "autonomy-approvals" and data.get("approvals"):
            data["approvals"] = []
            removed = True
        if not removed and mid not in data.get("exclude", []):
            # Chosen by the project itself (its shape, stack or situation), or pulled in by another module.
            data.setdefault("exclude", []).append(mid)
    for mid, vals in (answers or {}).items():
        data.setdefault("answers", {}).setdefault(mid, {}).update(vals)
    new = Profile.model_validate(data)
    try:
        catalog.resolve(new)
    except Exception as exc:  # noqa: BLE001 — CatalogError: say it plainly
        raise ChangeError(str(exc)) from exc
    return new


def plan_change(factory: Path, *, add: list[str] | None = None, remove: list[str] | None = None,
                answers: dict[str, dict[str, Any]] | None = None, catalog: Catalog | None = None) -> dict[str, Any]:
    """What a change would do, without doing it: modules in and out (including ones pulled in or
    dropped as dependencies), questions the new modules ask, features switched on or off."""
    from msf.assemble import GenerateError, answers_for  # noqa: PLC0415

    factory = factory.resolve()
    catalog = catalog or Catalog.load()
    lock = _lock(factory)
    before_profile = Profile.model_validate(lock["profile"])
    new = changed_profile(before_profile, catalog, add=add, remove=remove, answers=answers)
    before = [m.id for m in catalog.resolve(before_profile)]
    after_mods = catalog.resolve(new)
    after = [m.id for m in after_mods]
    added = [m for m in after if m not in before]
    removed = [m for m in before if m not in after]
    questions, missing = [], []
    for m in after_mods:
        if m.id not in added or not m.spec.questions:
            continue
        questions.append({"module": m.id, "title": m.spec.title, "questions": [q.model_dump(mode="json") for q in m.spec.questions],
                          "answers": (new.answers or {}).get(m.id, {})})
        try:
            answers_for(m, new)
        except GenerateError as exc:
            missing.append(str(exc))
    feats = lambda ids: sorted({f for i in ids for f in catalog.get(i).spec.kernel_features})  # noqa: E731
    return {
        "factory": str(factory), "before": before, "after": after, "added": added, "removed": removed,
        "implied_added": [m for m in added if m not in (add or [])], "implied_removed": [m for m in removed if m not in (remove or [])],
        "features_on": [f for f in feats(after) if f not in feats(before)], "features_off": [f for f in feats(before) if f not in feats(after)],
        "questions": questions, "missing_answers": missing, "profile": new.model_dump(mode="json"),
        "behind_catalog": drift(factory, catalog)["behind"],
    }


def change(factory: Path, *, add: list[str] | None = None, remove: list[str] | None = None, answers: dict[str, dict[str, Any]] | None = None,
           prefer: str | None = None, rebuild: bool = True, catalog: Catalog | None = None, log=print) -> dict[str, Any]:
    """Add/remove modules: regenerate with the changed profile and merge, keeping local changes.
    A module's files the factory changed locally conflict on removal (reported; nothing applied)."""
    factory = factory.resolve()
    if not gitops.is_repo(factory):
        return {"status": "error", "error": "the factory has no git repository of its own (generated with init_git=False?)"}
    catalog = catalog or Catalog.load()
    try:
        plan = plan_change(factory, add=add, remove=remove, answers=answers, catalog=catalog)
    except ChangeError as exc:
        return {"status": "error", "error": str(exc)}
    if plan["missing_answers"]:
        return {"status": "needs-answers", **plan}
    if not plan["added"] and not plan["removed"] and not answers:
        return {"status": "up-to-date", **plan}
    res = _regenerate(factory, Profile.model_validate(plan["profile"]), catalog, event="change", prefer=prefer, rebuild=rebuild, log=log,
                      extra={"added": plan["added"], "removed": plan["removed"]})
    return {**plan, **res}


# ---------------------------------------------------------------------------
# Harvest
# ---------------------------------------------------------------------------


def _target(rel: str, origin: str) -> tuple[str, str | None]:
    """(category, repo-relative target path or None) for a factory file and its lock origin."""
    if rel.startswith("knowledge/"):
        return "project", None
    if origin.startswith("kernel:"):
        return "kernel", "kernel/" + origin.split(":", 1)[1]
    if origin.startswith("module:"):
        _, mid, sub = origin.split(":", 2)
        return "module", f"modules/{mid}/{sub}"
    if origin.startswith("template:"):
        _, mid, sub = origin.split(":", 2)
        return "template", f"modules/{mid}/{sub}"
    if origin.startswith("generated:"):
        return "generated", None
    # New files: guess the home from the path.
    parts = rel.split("/")
    if rel.startswith("studio/src/modules/") and len(parts) > 4:
        return "module", f"modules/{parts[3]}/ui/{'/'.join(parts[4:])}"
    if rel.startswith("modules/") and len(parts) > 2:
        return "module", f"modules/{parts[1]}/{'/'.join(parts[2:])}"
    if parts[0] in ("engine", "studio", "docs"):
        return "kernel", f"kernel/{rel}"
    return "new", None


def harvest(factory: Path) -> dict[str, Any]:
    factory = factory.resolve()
    if not gitops.is_repo(factory):
        return {"error": "the factory has no git repository of its own"}
    lock = _lock(factory)
    files = lock.get("files", {})
    gitops.commit_all(factory, "Local changes (harvest snapshot)") if gitops.git(factory, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main" else None
    out = []
    for line in gitops.git(factory, "diff", "--name-status", "upstream", "main").splitlines():
        status, _, rel = line.partition("\t")
        rel = rel.split("\t")[-1]
        if not rel or rel.startswith(SKIP_HARVEST_PREFIXES):
            continue
        info = files.get(rel, {})
        origin = info.get("origin", "")
        category, target = _target(rel, origin)
        if info.get("modified_by") and category == "module":
            category, note = "insert-modified", f"also changed at generation by inserts of {', '.join(info['modified_by'])}: merge by hand"
        else:
            note = ""
        diff = gitops.git(factory, "diff", "upstream", "main", "--", rel)
        out.append({"path": rel, "status": status[:1], "origin": origin or "new", "category": category, "target": target,
                    "mappable": category in ("kernel", "module") and target is not None, "note": note, "diff": diff[:6000]})
    by_cat: dict[str, int] = {}
    for c in out:
        by_cat[c["category"]] = by_cat.get(c["category"], 0) + 1
    return {"factory": str(factory), "changes": out, "summary": by_cat}


def _bump(version: str) -> str:
    parts = (version or "0.1.0").split(".")
    while len(parts) < 3:
        parts.append("0")
    try:
        parts[2] = str(int(parts[2]) + 1)
    except ValueError:
        parts[2] = "1"
    return ".".join(parts[:3])


def apply_harvest(factory: Path, *, files: list[str] | None = None, branch: str | None = None, log=print) -> dict[str, Any]:
    """Apply the mappable changes onto a new catalog branch in a separate worktree."""
    factory = factory.resolve()
    h = harvest(factory)
    if "error" in h:
        return h
    picked = [c for c in h["changes"] if c["mappable"] and (not files or c["path"] in files)]
    if not picked:
        return {**h, "applied": [], "note": "nothing mappable to apply"}
    repo = repo_root()
    name = branch or f"harvest/{Path(factory).parent.name or 'factory'}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    wt = repo / ".msf" / "harvest" / name.replace("/", "-")
    wt.parent.mkdir(parents=True, exist_ok=True)
    gitops.git(repo, "worktree", "add", "-q", "-b", name, str(wt), "HEAD")
    applied, conflicts, bumped = [], [], set()
    for c in picked:
        target = wt / c["target"]
        main_text = gitops.git(factory, "show", f"main:{c['path']}", check=False) if c["status"] != "D" else None
        base_text = gitops.git(factory, "show", f"upstream:{c['path']}", check=False) if c["status"] != "A" else ""
        if c["status"] == "D":
            if target.exists():
                target.unlink()
                applied.append(c["path"])
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or c["status"] == "A":
            target.write_text((main_text or "").replace("\r\n", "\n"), encoding="utf-8", newline="\n")
            applied.append(c["path"])
        else:
            lf = lambda t: (t or "").replace("\r\n", "\n")  # noqa: E731 — checkouts may be CRLF, git show is LF
            current = lf(target.read_text(encoding="utf-8", errors="replace"))
            if current == lf(base_text):
                target.write_text(lf(main_text), encoding="utf-8", newline="\n")
                applied.append(c["path"])
            else:
                with tempfile.TemporaryDirectory() as td:
                    cur, base, other = Path(td) / "cur", Path(td) / "base", Path(td) / "other"
                    cur.write_text(current, encoding="utf-8", newline="\n")
                    base.write_text(lf(base_text), encoding="utf-8", newline="\n")
                    other.write_text(lf(main_text), encoding="utf-8", newline="\n")
                    proc = subprocess.run(["git", "merge-file", "-L", "catalog", "-L", "generated", "-L", "factory", str(cur), str(base), str(other)], capture_output=True, text=True, check=False)
                    target.write_text(cur.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
                (conflicts if proc.returncode > 0 else applied).append(c["path"])
        if c["target"].startswith("modules/"):
            bumped.add(c["target"].split("/")[1])
    for mid in sorted(bumped):
        my = wt / "modules" / mid / "module.yaml"
        if my.exists():
            text = my.read_text(encoding="utf-8")
            import re  # noqa: PLC0415

            m = re.search(r"^version:\s*([^\s#]+)", text, re.M)
            if m:
                my.write_text(text[: m.start(1)] + _bump(m.group(1)) + text[m.end(1):], encoding="utf-8")
    if bumped or any(c["target"].startswith("kernel/") for c in picked):
        kv = wt / "kernel" / "VERSION"
        if any(c["target"].startswith("kernel/") for c in picked) and kv.exists():
            kv.write_text(_bump(kv.read_text(encoding="utf-8").strip()) + "\n", encoding="utf-8")
    gitops.git(wt, "add", "-A")
    gitops.git(wt, "commit", "-q", "-m", f"Harvest from {factory}\n\n" + "\n".join(f"- {p}" for p in applied + conflicts), check=False)
    _changelog(factory, {"event": "harvest", "branch": name, "applied": applied, "conflicts": conflicts})
    return {**h, "branch": name, "worktree": str(wt), "applied": applied, "conflicts": conflicts, "bumped": sorted(bumped),
            "next": "review the branch (run `uv run pytest -q` in metafactory/ of the worktree), then merge it; remove the worktree with `git worktree remove`"}
