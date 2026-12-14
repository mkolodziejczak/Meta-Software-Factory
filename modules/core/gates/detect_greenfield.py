# /// script
# requires-python = ">=3.12"
# ///
"""Is this workspace greenfield? No git repos and no build manifests within a
few levels means the scaffold agent runs INSTEAD of the setup agent.

Sets ``vars.greenfield`` so the two agent phases can each carry a ``when``.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402

MANIFESTS = (
    "package.json", "pyproject.toml", "requirements.txt", "go.mod", "Cargo.toml",
    "pubspec.yaml", "pom.xml", "build.gradle", "build.gradle.kts", "*.csproj", "*.sln",
    "Makefile", "CMakeLists.txt", "composer.json", "Gemfile", "mix.exs",
)
MAX_DEPTH = 4
IGNORE = {".git", "node_modules", ".venv", "venv", "__pycache__", ".swarm", ".builder", ".factory", "dist", "build"}

ctx = context()
ws = Path(ctx["workspace"])
repos = list(ctx.get("repos", []))


def has_manifest(root: Path, depth: int) -> str | None:
    if depth > MAX_DEPTH:
        return None
    for pat in MANIFESTS:
        hit = next(root.glob(pat), None)
        if hit:
            return str(hit)
    for child in root.iterdir():
        if child.is_dir() and child.name not in IGNORE and not child.name.startswith("."):
            hit = has_manifest(child, depth + 1)
            if hit:
                return hit
    return None


manifest = has_manifest(ws, 0) if ws.exists() else None
greenfield = not repos and manifest is None
verdict(
    True,
    "greenfield — empty workspace, scaffolding comes first" if greenfield else f"existing codebase ({len(repos)} repo(s); manifest {manifest or 'n/a'})",
    detail={"repos": repos, "manifest": manifest},
    vars={"greenfield": greenfield},
)
