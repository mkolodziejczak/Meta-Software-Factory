"""Applying modules' inserts to the library content other modules placed."""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Any

import yaml

from msf.model import Insert

FILES = {"process": ("processes", "process.yaml"), "harness": ("harnesses", "harness.yaml"), "team": ("teams", "team.yaml")}


class InsertError(Exception):
    pass


def targets(root: Path, into: str) -> list[Path]:
    kind, _, pattern = into.partition(":")
    folder, fname = FILES[kind]
    base = root / folder
    if not base.is_dir():
        return []
    return sorted(p / fname for p in base.iterdir() if (p / fname).is_file() and fnmatch.fnmatch(p.name, pattern or "*"))


# libyaml's loader when present: the same data, several times faster (dumping stays pure Python so
# generated files do not change).
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _load(p: Path) -> dict[str, Any]:
    return yaml.load(p.read_text(encoding="utf-8"), Loader=_Loader) or {}  # noqa: S506 — a safe loader


def _dump(p: Path, data: dict[str, Any]) -> None:
    p.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")


def _insert_in_list(items: list[dict[str, Any]], anchor: str, new: dict[str, Any], *, before: bool) -> bool:
    """Insert next to the item whose id is `anchor`, searching nested `body` lists too."""
    for i, it in enumerate(items):
        if it.get("id") == anchor:
            items.insert(i if before else i + 1, new)
            return True
        body = it.get("body")
        if isinstance(body, list) and _insert_in_list(body, anchor, new, before=before):
            return True
    return False


def _ids(items: list[dict[str, Any]]) -> set[str]:
    out = set()
    for it in items:
        out.add(it.get("id"))
        if isinstance(it.get("body"), list):
            out |= _ids(it["body"])
    return out


def apply(root: Path, module_id: str, ins: Insert) -> list[Path]:
    """Apply one insert; returns the files changed. Raises when nothing could take it, unless optional."""
    kind = ins.into.split(":", 1)[0]
    changed: list[Path] = []
    wildcard = "*" in ins.into
    for path in targets(root, ins.into):
        data = _load(path)
        did = False
        if ins.step is not None or ins.phase is not None:
            new = dict(ins.step if ins.step is not None else ins.phase)  # type: ignore[arg-type]
            key = "steps" if kind == "process" else "phases"
            items = data.setdefault(key, [])
            if new.get("id") in _ids(items):
                continue  # already there (idempotent)
            did = _insert_in_list(items, ins.before or ins.after or "", new, before=bool(ins.before))
        elif ins.add_check is not None:
            for st in data.get("steps", []):
                if any(fnmatch.fnmatch(st.get("id", ""), pat) for pat in ins.to_steps):
                    checks = st.get("check") or []
                    if isinstance(checks, str):
                        checks = [checks]
                    if ins.add_check not in checks:
                        checks.append(ins.add_check)
                        st["check"] = checks
                    did = True
        elif ins.add_rule is not None:
            rules = data.setdefault("rules", [])
            if ins.add_rule not in rules:
                rules.append(ins.add_rule)
            did = True
        elif ins.add_role is not None:
            roles = data.setdefault("roles", [])
            if not any(r.get("id") == ins.add_role.get("id") for r in roles):
                roles.append(dict(ins.add_role))
                lead = next((r for r in roles if r.get("id") == "lead"), None)
                if lead is not None:
                    lead.setdefault("may_delegate_to", [])
                    if ins.add_role["id"] not in lead["may_delegate_to"]:
                        lead["may_delegate_to"].append(ins.add_role["id"])
            did = True
        if did:
            _dump(path, data)
            changed.append(path)
    if not changed and not ins.optional and not wildcard:
        raise InsertError(f"module {module_id}: insert into {ins.into!r} found nothing to change"
                          + (f" (anchor {ins.after or ins.before!r})" if (ins.after or ins.before) else ""))
    return changed
