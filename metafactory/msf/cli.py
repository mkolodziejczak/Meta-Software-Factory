"""msf — the metafactory's command line. Everything the metafactory GUI does is here too."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from msf import __version__
from msf.catalog import Catalog, CatalogError, repo_root
from msf.model import CATEGORY_LABELS, Profile


def _out(data, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, default=str))
    elif isinstance(data, str):
        print(data)
    else:
        print(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def cmd_catalog(args) -> int:
    cat = Catalog.load()
    if args.json:
        _out([{**m.spec.model_dump(mode="json"), "dir": str(m.dir)} for m in cat.modules.values()], True)
        return 0
    for cat_id, mods in cat.by_category().items():
        if not mods:
            continue
        print(f"\n{CATEGORY_LABELS.get(cat_id, cat_id)}")
        for m in sorted(mods, key=lambda x: x.id):
            print(f"  {m.id:32} {m.spec.version:8} {m.spec.summary[:90]}")
    for mid, p in cat.problems.items():
        print(f"\n! {mid}: {p}", file=sys.stderr)
    return 1 if cat.problems else 0


def cmd_show(args) -> int:
    m = Catalog.load().get(args.module)
    data = m.spec.model_dump(mode="json")
    data["dir"] = str(m.dir)
    data["contents"] = sorted(p.relative_to(m.dir).as_posix() for p in m.dir.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    _out(data, args.json)
    return 0


def _profile(path: str) -> Profile:
    from msf.generate import load_profile  # noqa: PLC0415

    return load_profile(Path(path))


def cmd_resolve(args) -> int:
    cat = Catalog.load()
    prof = _profile(args.profile)
    mods = cat.resolve(prof)
    data = {"requested": cat.requested(prof), "resolved": [m.id for m in mods], "suggested": cat.suggestions(prof)}
    _out(data, args.json)
    return 0


def cmd_generate(args) -> int:
    from msf.generate import generate  # noqa: PLC0415

    prof = _profile(args.profile)
    g = generate(prof, Path(args.out), build_studio=not args.no_studio, check=not args.no_check, fixture_run=args.fixture_run, place=not args.no_place, log=lambda m: print(m, file=sys.stderr))
    if g.report is not None:
        print(g.report.text())
    print(f"\nfactory: {g.result.out}")
    for w in g.result.warnings:
        print(f"warning: {w}")
    if g.placed:
        print("excluded from git in: " + ", ".join(g.placed))
    return 0 if (g.report is None or g.report.passed) else 1


def cmd_validate(args) -> int:
    from msf import validate  # noqa: PLC0415

    path = Path(args.factory).resolve()
    lock = json.loads((path / "factory.lock").read_text(encoding="utf-8"))
    prof = Profile.model_validate(lock["profile"])
    rep = validate.run_all(path, allowed_clis=prof.coding_agents.allowed if prof.interactive else [], studio_built=None, fixture_run=args.fixture_run,
                           fixture_agents=args.agent or None, log=lambda m: print(m, file=sys.stderr))
    print(rep.text())
    return 0 if rep.passed else 1


def cmd_list(args) -> int:
    from msf.generate import prune, registry  # noqa: PLC0415

    if args.prune:
        for p in prune():
            print(f"forgot {p}", file=sys.stderr)

    items = registry()
    if args.json:
        _out(items, True)
        return 0
    for r in items:
        exists = Path(r["path"]).exists()
        print(f"{r['id']:24} {r['generated_at']}  {'ok ' if r.get('validated') else '?  ' if r.get('validated') is None else 'FAIL'}  {r['path']}{'' if exists else '  (missing)'}")
    return 0


def cmd_retire(args) -> int:
    from msf.generate import remove  # noqa: PLC0415

    remove(Path(args.factory))
    print(f"removed {args.factory}")
    return 0


def cmd_place(args) -> int:
    from msf import privacy  # noqa: PLC0415

    path = Path(args.factory).resolve()
    lock = json.loads((path / "factory.lock").read_text(encoding="utf-8"))
    ws = [(path.parent / w["path"]).resolve() for w in lock["profile"].get("workspaces", [])]
    done = privacy.place(path, ws)
    print("excluded from git in: " + (", ".join(done) or "no git repositories found"))
    return 0


def cmd_upgrade(args) -> int:
    from msf.lifecycle import upgrade  # noqa: PLC0415

    res = upgrade(Path(args.factory), dry_run=args.dry_run, log=lambda m: print(m, file=sys.stderr))
    _out(res, args.json)
    return 0 if res.get("status") in ("upgraded", "up-to-date", "dry-run") else 1


def cmd_harvest(args) -> int:
    from msf.lifecycle import apply_harvest, harvest  # noqa: PLC0415

    res = harvest(Path(args.factory))
    if args.apply:
        res = apply_harvest(Path(args.factory), files=args.file or None, branch=args.branch, log=lambda m: print(m, file=sys.stderr))
    _out(res, args.json)
    return 0


def _answers(pairs: list[str] | None) -> dict[str, dict]:
    """--answer module.question=value (value parsed as YAML: numbers, true/false, [lists])."""
    out: dict[str, dict] = {}
    for pair in pairs or []:
        key, sep, value = pair.partition("=")
        mod, dot, q = key.partition(".")
        if not sep or not dot:
            raise SystemExit(f"--answer expects module.question=value, got {pair!r}")
        out.setdefault(mod, {})[q] = yaml.safe_load(value)
    return out


def cmd_change(args) -> int:
    from msf.lifecycle import ChangeError, change, plan_change  # noqa: PLC0415

    path = Path(args.factory)
    if args.dry_run:
        try:
            res = plan_change(path, add=args.add, remove=args.remove, answers=_answers(args.answer))
        except ChangeError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        res.pop("profile", None)
        if args.json:
            _out(res, True)
            return 0
        print("would add:    " + (", ".join(res["added"]) or "nothing"))
        print("would remove: " + (", ".join(res["removed"]) or "nothing"))
        if res["implied_added"] or res["implied_removed"]:
            print("  (as dependencies: " + ", ".join([f"+{m}" for m in res["implied_added"]] + [f"-{m}" for m in res["implied_removed"]]) + ")")
        for f in res["features_on"]:
            print(f"switches on:  {f}")
        for f in res["features_off"]:
            print(f"switches off: {f}")
        for m in res["missing_answers"]:
            print(f"needs an answer: {m}")
        if res["behind_catalog"]:
            print("note: the factory is also behind the catalog; the change brings it up to date too")
        return 0 if not res["missing_answers"] else 1
    res = change(path, add=args.add, remove=args.remove, answers=_answers(args.answer), prefer=args.prefer, log=lambda m: print(m, file=sys.stderr))
    res.pop("profile", None)
    _out(res, args.json)
    return 0 if res.get("status") in ("changed", "up-to-date") else 1


def cmd_new_module(args) -> int:
    from msf.scaffold import ScaffoldError, new_module  # noqa: PLC0415

    try:
        res = new_module(args.id, category=args.category, title=args.title or "", summary=args.summary or "", parts=args.part or None)
    except ScaffoldError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        _out(res, True)
        return 0
    print(f"created modules/{res['id']} ({', '.join(res['parts'])})")
    for f in res["files"]:
        print(f"  {f}")
    print(f"  test: {Path(res['test']).name}")
    print("next:")
    for n in res["next"]:
        print(f"  - {n}")
    return 0


def cmd_self(args) -> int:
    from msf.generate import generate, load_profile  # noqa: PLC0415

    prof = load_profile(repo_root() / "metafactory" / "profile.yaml")
    out = repo_root() / ".metafactory"
    if out.exists() and args.force:
        from msf.lifecycle import rmtree  # noqa: PLC0415

        rmtree(out)
    g = generate(prof, out, check=not args.no_check, place=False, log=lambda m: print(m, file=sys.stderr))
    if g.report is not None:
        print(g.report.text())
    print(f"\nmetafactory app: {out}\nstart it: cd {out / 'engine'} && uv run factory serve")
    return 0 if (g.report is None or g.report.passed) else 1


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # module icons are emoji; Windows consoles are not UTF-8
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="msf", description=f"Meta Software Factory {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("catalog", help="list the module catalog")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_catalog)

    s = sub.add_parser("show", help="one module in detail")
    s.add_argument("module")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_show)

    r = sub.add_parser("resolve", help="which modules a profile gets (with dependencies) and which are suggested")
    r.add_argument("profile")
    r.add_argument("--json", action="store_true")
    r.set_defaults(fn=cmd_resolve)

    g = sub.add_parser("generate", help="generate a factory from a profile")
    g.add_argument("profile")
    g.add_argument("--out", required=True, help="the factory folder to create (e.g. <project>/.factory); must be empty")
    g.add_argument("--no-studio", action="store_true", help="skip building the studio")
    g.add_argument("--no-check", action="store_true", help="skip validation gates")
    g.add_argument("--no-place", action="store_true", help="do not write git exclusions into the project's repositories")
    g.add_argument("--fixture-run", action="store_true", help="also run a real short task on a sample workspace (uses a coding agent)")
    g.set_defaults(fn=cmd_generate)

    v = sub.add_parser("validate", help="re-run the validation gates on a generated factory")
    v.add_argument("factory")
    v.add_argument("--fixture-run", action="store_true", help="also run a real short task on a sample repo")
    v.add_argument("--agent", action="append", choices=["claude", "codex", "copilot", "pi"], help="coding agent(s) for the fixture run (repeatable)")
    v.set_defaults(fn=cmd_validate)

    ls = sub.add_parser("list", help="factories generated on this machine")
    ls.add_argument("--json", action="store_true")
    ls.add_argument("--prune", action="store_true", help="forget factories whose folder no longer exists")
    ls.set_defaults(fn=cmd_list)

    rt = sub.add_parser("retire", help="delete a generated factory and forget it")
    rt.add_argument("factory")
    rt.set_defaults(fn=cmd_retire)

    pl = sub.add_parser("place", help="(re)write the git exclusions for a factory's project repositories")
    pl.add_argument("factory")
    pl.set_defaults(fn=cmd_place)

    up = sub.add_parser("upgrade", help="bring a factory to the current kernel and catalog (3-way merge with its local changes)")
    up.add_argument("factory")
    up.add_argument("--dry-run", action="store_true")
    up.add_argument("--json", action="store_true")
    up.set_defaults(fn=cmd_upgrade)

    hv = sub.add_parser("harvest", help="what a factory changed locally, mapped back to kernel and modules; --apply to propose it")
    hv.add_argument("factory")
    hv.add_argument("--apply", action="store_true", help="apply the mappable changes to the catalog on a new branch")
    hv.add_argument("--file", action="append", help="only these factory paths (repeatable)")
    hv.add_argument("--branch", default=None)
    hv.add_argument("--json", action="store_true")
    hv.set_defaults(fn=cmd_harvest)

    ch = sub.add_parser("change", help="add or remove modules of an existing factory (keeps its local changes)")
    ch.add_argument("factory")
    ch.add_argument("--add", action="append", default=[], metavar="MODULE")
    ch.add_argument("--remove", action="append", default=[], metavar="MODULE")
    ch.add_argument("--answer", action="append", default=[], metavar="MODULE.QUESTION=VALUE", help="answers for the questions of added modules")
    ch.add_argument("--prefer", choices=["local", "upstream"], default=None, help="on conflicts, keep the factory's version or take the catalog's")
    ch.add_argument("--dry-run", action="store_true", help="show what would change")
    ch.add_argument("--json", action="store_true")
    ch.set_defaults(fn=cmd_change)

    nm = sub.add_parser("new-module", help="create a new catalog module that is valid from the start")
    nm.add_argument("id", help="module id; the category prefix is added when missing (e.g. 'release' -> 'workflow-release')")
    nm.add_argument("--category", required=True, choices=["shape", "stack", "situation", "workflow", "quality-gate", "integration", "ux", "feature", "extra", "autonomy"])
    nm.add_argument("--title", default=None)
    nm.add_argument("--summary", default=None)
    nm.add_argument("--part", action="append", choices=["rules", "skill", "process", "pipeline", "gate", "engine", "ui"],
                    help="what to start with (repeatable); default depends on the category")
    nm.add_argument("--json", action="store_true")
    nm.set_defaults(fn=cmd_new_module)

    sf = sub.add_parser("self", help="generate the metafactory app itself into .metafactory/")
    sf.add_argument("--force", action="store_true", help="replace an existing .metafactory/")
    sf.add_argument("--no-check", action="store_true")
    sf.set_defaults(fn=cmd_self)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except CatalogError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
