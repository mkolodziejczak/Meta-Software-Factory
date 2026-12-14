"""Catalog-wide invariants: every module loads, ids are unique, content validates, inserts land."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import pytest
import yaml

from msf.catalog import Catalog, CONTENT_DIRS
from msf.inserts import targets

CAT = Catalog.load()
LIB_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
FORBIDDEN = [
    re.compile(r"\bvexor\b", re.I),
    re.compile(r"\bImprover\b"),
    re.compile(r"Sandler", re.I),
    re.compile(r"ChainSaw", re.I),
    re.compile(r"C:\\Users\\", re.I),
    re.compile(r"/c/Users/", re.I),
    re.compile(r"AskUserQuestion"),
]


def test_catalog_loads_without_problems():
    assert not CAT.problems, CAT.problems
    assert "core" in CAT.modules


@pytest.mark.parametrize("mid", sorted(CAT.modules))
def test_module_shape(mid):
    m = CAT.get(mid)
    assert m.spec.category == "core" or "core" in m.spec.requires or m.spec.category == "metafactory", f"{mid} must require core"
    prefix = {"shape": "shape-", "stack": "stack-", "situation": "situation-", "workflow": "workflow-", "quality-gate": "gate-",
              "integration": "integration-", "ux": "ux-", "feature": "feature-", "extra": "extra-"}.get(m.spec.category)
    if prefix:
        assert mid.startswith(prefix), f"{mid}: category {m.spec.category} ids start with {prefix}"
    unknown = sorted(p.name for p in m.dir.iterdir() if p.is_dir() and p.name not in CONTENT_DIRS and p.name not in ("tests", "__pycache__"))
    assert not unknown, f"{mid}: unknown folders {unknown}"
    assert m.spec.summary, f"{mid}: summary missing"


def _items(folder: str):
    for m in CAT.modules.values():
        d = m.dir / folder
        if d.is_dir():
            for item in d.iterdir():
                if item.name != "__pycache__":
                    yield m.id, item


@pytest.mark.parametrize("folder", ["teams", "processes", "harnesses", "agents", "recipes", "rules", "gates", "skills", "knowledge"])
def test_ids_unique_across_catalog(folder):
    seen = defaultdict(list)
    for mid, item in _items(folder):
        seen[item.name].append(mid)
    dup = {k: v for k, v in seen.items() if len(v) > 1}
    assert not dup, f"{folder}: provided by several modules: {dup}"


def test_library_items_parse_and_ids_match():
    for folder, fname in (("teams", "team.yaml"), ("processes", "process.yaml"), ("harnesses", "harness.yaml"), ("agents", "agent.yaml")):
        for mid, item in _items(folder):
            f = item / fname
            assert f.is_file(), f"{mid}: {item} has no {fname}"
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            assert data.get("id") == item.name, f"{mid}: {f} id {data.get('id')!r} != folder {item.name!r}"
            assert LIB_ID.fullmatch(item.name), f"{mid}: {item.name} is not a valid library id"
    for mid, item in _items("recipes"):
        data = yaml.safe_load(item.read_text(encoding="utf-8"))
        assert data.get("id") == item.stem, f"{mid}: recipe {item.name} id mismatch"


def test_gates_compile():
    for mid, item in _items("gates"):
        if item.suffix == ".py":
            compile(item.read_text(encoding="utf-8"), str(item), "exec")


def test_skills_have_frontmatter():
    for mid, item in _items("skills"):
        text = (item / "SKILL.md").read_text(encoding="utf-8")
        assert text.startswith("---") and "\nname:" in text and "\ndescription:" in text, f"{mid}: {item.name}/SKILL.md frontmatter"
        assert item.name.startswith("factory-"), f"{mid}: skill {item.name} must start with factory-"


def test_content_is_universal():
    bad = []
    for m in CAT.modules.values():
        for p in m.dir.rglob("*"):
            if not p.is_file() or p.suffix not in (".md", ".yaml", ".yml", ".py", ".ts", ".tsx", ".j2", ".json", ".toml"):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            for pat in FORBIDDEN:
                if pat.search(text):
                    bad.append(f"{p.relative_to(CAT.root)}: {pat.pattern}")
    assert not bad, "project-specific or CLI-specific content:\n" + "\n".join(bad)


def test_targeted_inserts_have_a_provider():
    """A non-optional insert into kind:id needs some module providing that id."""
    provided = defaultdict(set)
    for folder, kind in (("teams", "team"), ("processes", "process"), ("harnesses", "harness")):
        for mid, item in _items(folder):
            provided[kind].add(item.name)
    for m in CAT.modules.values():
        for ins in m.spec.inserts:
            kind, _, ident = ins.into.partition(":")
            if "*" in ident or ins.optional:
                continue
            assert ident in provided[kind], f"{m.id}: insert into {ins.into} but no module provides it"
