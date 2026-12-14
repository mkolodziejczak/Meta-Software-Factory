"""Generate a factory end to end: assemble, build the studio, validate, record, place."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from msf import gitops, privacy, studio, validate
from msf.assemble import Result, assemble
from msf.catalog import Catalog, repo_root
from msf.model import Profile


@dataclass
class Generated:
    result: Result
    report: validate.Report | None
    placed: dict[str, bool]


def load_profile(path: Path) -> Profile:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Profile.model_validate(data)


def registry_path() -> Path:
    return repo_root() / ".msf" / "registry.json"


def registry() -> list[dict[str, Any]]:
    p = registry_path()
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


def record(out: Path, res: Result, report: validate.Report | None) -> None:
    items = [r for r in registry() if Path(r["path"]).resolve() != out.resolve()]
    items.append({
        "id": res.lock.profile["name"],
        "name": res.lock.profile.get("title") or res.lock.profile["name"],
        "kind": res.lock.profile.get("kind", "factory"),
        "path": str(out.resolve()),
        "generated_at": res.lock.generated_at,
        "kernel": res.lock.kernel,
        "modules": res.lock.modules,
        "validated": None if report is None else report.passed,
        "checks": None if report is None else report.to_json(),
    })
    p = registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, indent=1), encoding="utf-8")


def forget(path: Path) -> bool:
    items = registry()
    keep = [r for r in items if Path(r["path"]).resolve() != path.resolve()]
    registry_path().write_text(json.dumps(keep, indent=1), encoding="utf-8")
    return len(keep) != len(items)


def prune() -> list[str]:
    """Forget registry entries whose factory folder no longer exists."""
    items = registry()
    keep = [r for r in items if (Path(r["path"]) / "factory.lock").exists()]
    gone = [r["path"] for r in items if r not in keep]
    if gone:
        registry_path().write_text(json.dumps(keep, indent=1), encoding="utf-8")
    return gone


def generate(
    profile: Profile,
    out: Path,
    *,
    catalog: Catalog | None = None,
    build_studio: bool = True,
    check: bool = True,
    fixture_run: bool = False,
    place: bool = True,
    init_git: bool = True,
    log=print,
) -> Generated:
    out = out.resolve()
    log(f"assembling {profile.name} into {out} …")
    res = assemble(profile, out, catalog)
    log("modules: " + ", ".join(m.id for m in res.modules))
    built: tuple[bool, str] | None = None
    if build_studio:
        log("building the studio …")
        try:
            studio.build(out, log=log)
            built = (True, "studio/dist written")
        except studio.StudioBuildError as exc:
            built = (False, str(exc))
    if init_git:
        gitops.init(out, f"Generated {profile.name} by msf (kernel {res.lock.kernel['version']}+{res.lock.kernel['hash']})")
    report = None
    if check:
        report = validate.run_all(out, allowed_clis=profile.coding_agents.allowed if profile.interactive else [], studio_built=built, fixture_run=fixture_run, log=log)
    elif built is not None and not built[0]:
        raise studio.StudioBuildError(built[1])
    placed: dict[str, bool] = {}
    if place:
        workspaces = [(out.parent / w.path).resolve() for w in profile.workspaces]
        placed = privacy.place(out, workspaces)
    record(out, res, report)
    return Generated(res, report, placed)


def remove(path: Path) -> None:
    """Delete a generated factory folder and forget it (the metafactory's 'retire')."""
    path = path.resolve()
    if not (path / "factory.lock").exists():
        raise ValueError(f"{path} is not a generated factory (no factory.lock)")
    from msf.lifecycle import rmtree  # noqa: PLC0415 — the factory's own .git has read-only objects

    rmtree(path)
    forget(path)


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
