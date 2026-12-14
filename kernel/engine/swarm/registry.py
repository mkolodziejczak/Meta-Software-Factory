"""The harness library: a directory of harness directories.

    harnesses/
      builder/
        harness.yaml        <- HarnessSpec
        agents/*.md         <- briefs
        gates/*.py          <- deterministic scripts
      research/
        harness.yaml
        ...

One folder per harness keeps a configuration self-contained and versionable:
copy the folder, you have copied the harness. The studio edits ``harness.yaml``
and the brief files in place; nothing is stored in a database that is not also
on disk here, so a harness can be reviewed in a diff and shared as a zip.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

from swarm.spec import HarnessSpec
from swarm.state import replace_retrying

SPEC_FILENAME = "harness.yaml"


class RegistryError(RuntimeError):
    pass


@dataclass
class HarnessEntry:
    id: str
    dir: Path
    spec: HarnessSpec
    problems: list[str]


def load_spec(harness_dir: str | Path) -> HarnessSpec:
    path = Path(harness_dir) / SPEC_FILENAME
    if not path.exists():
        raise RegistryError(f"no {SPEC_FILENAME} in {harness_dir}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return HarnessSpec.model_validate(raw)


def save_spec(harness_dir: str | Path, spec: HarnessSpec) -> Path:
    path = Path(harness_dir) / SPEC_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    data = spec.model_dump(mode="json", exclude_none=True, by_alias=True)
    if spec.playbook is not None:
        # Compiled sections are derived on load; persisting them would let a
        # stale compilation shadow the playbook the user actually edited.
        for key in ("agents", "artifacts", "phases"):
            data.pop(key, None)
        # Inputs are only persisted when the user customised them.
        if [i.name for i in spec.inputs] == ["task", "docs_path"]:
            data.pop("inputs", None)
    # Atomic: a half-written YAML would break the next load of the whole library.
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
    replace_retrying(tmp, path)  # Windows: a reader holding the file makes a bare replace fail
    return path


class Library:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def dir_for(self, harness_id: str) -> Path:
        return self.root / harness_id

    def list(self) -> list[HarnessEntry]:
        out: list[HarnessEntry] = []
        for child in sorted(self.root.iterdir()):
            if not (child / SPEC_FILENAME).exists():
                continue
            try:
                spec = load_spec(child)
                out.append(HarnessEntry(id=spec.id, dir=child, spec=spec, problems=spec.validate_graph()))
            except Exception as exc:  # noqa: BLE001 — one broken harness must not hide the rest
                out.append(
                    HarnessEntry(
                        id=child.name,
                        dir=child,
                        spec=HarnessSpec(id=child.name if child.name.isidentifier() else "broken", name=child.name),
                        problems=[f"failed to load: {exc}"],
                    )
                )
        return out

    def get(self, harness_id: str) -> HarnessEntry:
        d = self.dir_for(harness_id)
        if not (d / SPEC_FILENAME).exists():
            raise RegistryError(f"harness {harness_id!r} not found in {self.root}")
        spec = load_spec(d)
        return HarnessEntry(id=spec.id, dir=d, spec=spec, problems=spec.validate_graph())

    def save(self, spec: HarnessSpec) -> HarnessEntry:
        d = self.dir_for(spec.id)
        (d / "agents").mkdir(parents=True, exist_ok=True)
        (d / "gates").mkdir(parents=True, exist_ok=True)
        save_spec(d, spec)
        # Make sure every referenced brief exists so the editor can open it.
        for agent in spec.agents.values():
            if not agent.brief:
                continue
            brief = d / agent.brief
            if not brief.exists():
                brief.parent.mkdir(parents=True, exist_ok=True)
                brief.write_text(
                    f"---\nname: {agent.id}\ndescription: {agent.description or agent.display}\n---\n\n"
                    f"# {agent.display}\n\n(Write this agent's brief.)\n",
                    encoding="utf-8",
                )
        return self.get(spec.id)

    def delete(self, harness_id: str) -> None:
        d = self.dir_for(harness_id)
        if d.exists():
            shutil.rmtree(d)

    def duplicate(self, harness_id: str, new_id: str, new_name: str | None = None) -> HarnessEntry:
        src = self.get(harness_id)
        dst = self.dir_for(new_id)
        if dst.exists():
            raise RegistryError(f"harness {new_id!r} already exists")
        shutil.copytree(src.dir, dst, ignore=shutil.ignore_patterns("__pycache__", ".venv"))
        spec = src.spec.model_copy(update={"id": new_id, "name": new_name or f"{src.spec.name} (copy)"})
        save_spec(dst, spec)
        return self.get(new_id)

    # --- files inside a harness dir (briefs, gates) --------------------

    def read_file(self, harness_id: str, rel: str) -> str:
        path = self._safe_path(harness_id, rel)
        return path.read_text(encoding="utf-8")

    def write_file(self, harness_id: str, rel: str, content: str) -> None:
        path = self._safe_path(harness_id, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def list_files(self, harness_id: str) -> list[str]:
        d = self.dir_for(harness_id)
        return sorted(
            str(p.relative_to(d)).replace("\\", "/")
            for p in d.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        )

    def _safe_path(self, harness_id: str, rel: str) -> Path:
        d = self.dir_for(harness_id).resolve()
        path = (d / rel).resolve()
        if d not in path.parents and path != d:
            raise RegistryError(f"path {rel!r} escapes the harness directory")
        return path
