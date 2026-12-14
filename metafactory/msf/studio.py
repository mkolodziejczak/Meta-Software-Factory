"""Building a factory's studio with its UI modules.

``npm ci`` is slow and identical for every factory on the same kernel, so the build happens in
a cache folder keyed by the kernel studio's package files: dependencies are installed once,
then each build copies the factory's ``studio/src`` in, runs ``tsc`` + ``vite build`` and copies
``dist/`` back. A factory carries its studio source, so it can also rebuild itself with npm.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

from msf.catalog import repo_root


class StudioBuildError(Exception):
    pass


def _npm() -> str:
    exe = shutil.which("npm") or shutil.which("npm.cmd")
    if not exe:
        raise StudioBuildError("npm is not on PATH; install Node 18+ to build factory studios")
    return exe


def cache_root() -> Path:
    return repo_root() / ".msf-cache"


def _deps_key(studio: Path) -> str:
    h = hashlib.sha256()
    for name in ("package.json", "package-lock.json"):
        p = studio / name
        if p.exists():
            h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


def _run(argv: list[str], cwd: Path, what: str, timeout: int = 900) -> None:
    proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-30:])
        raise StudioBuildError(f"{what} failed ({proc.returncode}):\n{tail}")


def build(factory_dir: Path, *, log=print) -> Path:
    """Build ``factory_dir/studio`` into ``factory_dir/studio/dist``. Returns the dist folder."""
    studio = factory_dir / "studio"
    if not (studio / "package.json").exists():
        raise StudioBuildError(f"{studio} has no package.json")
    work = cache_root() / f"studio-{_deps_key(studio)}"
    if not (work / "node_modules").is_dir():
        log(f"installing studio dependencies once into {work} …")
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        for name in ("package.json", "package-lock.json"):
            shutil.copyfile(studio / name, work / name)
        _run([_npm(), "ci", "--no-audit", "--no-fund"], work, "npm ci")
    # Fresh sources and config from the factory (it may have changed them: liquid software).
    for item in list(work.iterdir()):
        if item.name in ("node_modules", "package.json", "package-lock.json"):
            continue
        shutil.rmtree(item) if item.is_dir() else item.unlink()
    for item in studio.iterdir():
        if item.name in ("node_modules", "dist", "package.json", "package-lock.json"):
            continue
        if item.is_dir():
            shutil.copytree(item, work / item.name)
        else:
            shutil.copyfile(item, work / item.name)
    _run([_npm(), "run", "build"], work, "studio build")
    dist = studio / "dist"
    if dist.exists():
        shutil.rmtree(dist)
    shutil.copytree(work / "dist", dist)
    return dist
