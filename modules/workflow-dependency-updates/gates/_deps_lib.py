"""Shared toolkit of the dependency-update gates (module workflow-dependency-updates).

Finds the surfaces of the project (the cwds in the run's ``build_status`` or
``knowledge/build_status.json``; without those, the workspace and its sub-folders that hold a
manifest), detects each surface's ecosystems from its manifests and lockfiles, runs each
ecosystem's own tool to list outdated dependencies and known advisories, and normalises the
answers. Also: version comparison, manifest snapshots and the resolved version of a package after
an update (read from the lockfile or manifest).

Every tool is optional. A tool that is not installed, fails or says nothing useful becomes a note;
it never fails a gate on its own. Every subprocess is argv-only, UTF-8 decoded and time-bounded.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from _common import _CTX_RUN_DIR, _absolute_cwds, build_status_path, knowledge_path, read_json  # noqa: E402

TIMEOUT_S = int(os.environ.get("DEPS_TOOL_TIMEOUT_S", "900"))
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "env", "vendor", "build", "dist", "target", ".dart_tool",
             "bin", "obj", ".gradle", ".idea", ".vscode", "__pycache__", ".factory", "worktrees", ".next", "out"}

ECOSYSTEMS: dict[str, dict[str, Any]] = {
    "npm": {"label": "JavaScript", "manifests": ["package.json"],
            "locks": ["package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock"]},
    "python": {"label": "Python", "manifests": ["pyproject.toml", "requirements*.txt", "Pipfile", "setup.cfg"],
               "locks": ["uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock"]},
    "go": {"label": "Go", "manifests": ["go.mod"], "locks": ["go.sum"]},
    "cargo": {"label": "Rust", "manifests": ["Cargo.toml"], "locks": ["Cargo.lock"]},
    "pub": {"label": "Dart / Flutter", "manifests": ["pubspec.yaml"], "locks": ["pubspec.lock"]},
    "nuget": {"label": ".NET", "manifests": ["*.csproj", "*.fsproj", "*.vbproj", "Directory.Packages.props", "Directory.Build.props", "packages.config"],
              "locks": ["packages.lock.json"]},
    "composer": {"label": "PHP", "manifests": ["composer.json"], "locks": ["composer.lock"]},
    "maven": {"label": "Java (Maven)", "manifests": ["pom.xml"], "locks": []},
    "gradle": {"label": "JVM (Gradle)", "manifests": ["build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts",
                                                     "gradle/libs.versions.toml", "gradle.properties"],
               "locks": ["gradle.lockfile"]},
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

_NUM = re.compile(r"\d+")


def vtuple(v: str | None) -> tuple[int, ...] | None:
    """'^1.2.3' / 'v1.2' / '1.2.3-beta.1' -> (1, 2, 3); None when there is no number."""
    if not v:
        return None
    s = str(v).strip().lstrip("^~=<>!v ").split("+")[0]
    core = re.split(r"[-\s]", s, maxsplit=1)[0]
    nums = [int(x) for x in _NUM.findall(core)[:4]]
    if not nums:
        return None
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_prerelease(v: str | None) -> bool:
    s = str(v or "").lstrip("v")
    return bool(re.search(r"\d[-.]?(alpha|beta|rc|pre|preview|dev|snapshot|m\d)", s, re.I)) or ("-" in s.split("+")[0])


def compare(a: str | None, b: str | None) -> int:
    ta, tb = vtuple(a), vtuple(b)
    if ta is None or tb is None:
        return 0 if str(a) == str(b) else -1
    return (ta > tb) - (ta < tb)


def update_kind(current: str | None, latest: str | None) -> str:
    """patch | minor | major. 0.x minor bumps count as major (semver: anything may break), and a
    version that cannot be compared counts as major (unknown risk is high risk)."""
    c, lt = vtuple(current), vtuple(latest)
    if c is None or lt is None:
        return "major"
    if lt[0] != c[0]:
        return "major"
    if c[0] == 0 and lt[1] != c[1]:
        return "major"
    if lt[1] != c[1]:
        return "minor"
    return "patch"


def norm_name(eco: str, name: str) -> str:
    if eco == "python":
        return re.sub(r"[-_.]+", "-", name).lower()
    if eco in ("nuget", "composer"):
        return name.lower()
    return name


# ---------------------------------------------------------------------------
# Surfaces and detection
# ---------------------------------------------------------------------------

def _has(d: Path, pattern: str) -> bool:
    if any(c in pattern for c in "*?["):
        return any(d.glob(pattern))
    return (d / pattern).is_file()


def manifest_files(d: Path, eco: str | None = None) -> list[Path]:
    """The manifest and lock files of a folder (for one ecosystem, or all)."""
    out: list[Path] = []
    for e, spec in ECOSYSTEMS.items():
        if eco and e != eco:
            continue
        for pat in [*spec["manifests"], *spec["locks"]]:
            out += sorted(p for p in d.glob(pat) if p.is_file())
    seen: set[Path] = set()
    return [p for p in out if not (p in seen or seen.add(p))]  # type: ignore[func-returns-value]


def detect(d: Path) -> list[tuple[str, str]]:
    """[(ecosystem, tool)] for a folder, from its manifests and lockfiles."""
    found: list[tuple[str, str]] = []
    if (d / "package.json").is_file():
        tool = "pnpm" if (d / "pnpm-lock.yaml").is_file() else "yarn" if (d / "yarn.lock").is_file() else "npm"
        found.append(("npm", tool))
    if any(_has(d, p) for p in ECOSYSTEMS["python"]["manifests"]):
        found.append(("python", "uv" if (d / "uv.lock").is_file() or shutil.which("uv") else "pip"))
    if (d / "go.mod").is_file():
        found.append(("go", "go"))
    if (d / "Cargo.toml").is_file():
        found.append(("cargo", "cargo"))
    if (d / "pubspec.yaml").is_file():
        text = (d / "pubspec.yaml").read_text(encoding="utf-8", errors="replace")
        found.append(("pub", "flutter" if re.search(r"sdk:\s*flutter", text) else "dart"))
    if any(_has(d, p) for p in ("*.csproj", "*.fsproj", "*.vbproj", "*.sln")):
        found.append(("nuget", "dotnet"))
    if (d / "composer.json").is_file():
        found.append(("composer", "composer"))
    if (d / "pom.xml").is_file():
        found.append(("maven", "mvn"))
    if (d / "build.gradle").is_file() or (d / "build.gradle.kts").is_file():
        found.append(("gradle", "gradle"))
    return found


def surfaces(ctx: dict[str, Any]) -> list[tuple[str, Path]]:
    """(name, folder) per surface that holds a manifest. Build status first; else the workspace and
    its sub-folders (two levels) that hold one."""
    if ctx.get("run_dir") and not _CTX_RUN_DIR:
        _CTX_RUN_DIR.append(ctx["run_dir"])
    out: list[tuple[str, Path]] = []
    p = build_status_path(ctx)
    data = read_json(p) if p is not None else None
    repos = data.get("repos") if isinstance(data, dict) else None
    if isinstance(repos, list):
        for e in _absolute_cwds([r for r in repos if isinstance(r, dict)]):
            if e.get("cwd"):
                out.append((str(e.get("repo") or Path(e["cwd"]).name), Path(e["cwd"])))
    ws = Path(ctx["workspace"]) if ctx.get("workspace") else None
    if ws and ws.is_dir():
        out.append((ws.name or "workspace", ws))
        if not out[:-1]:  # nothing known from Configure: look one and two levels down
            for child in sorted(ws.iterdir()):
                if child.is_dir() and child.name not in SKIP_DIRS and not child.name.startswith("."):
                    out.append((child.name, child))
                    for grand in sorted(child.iterdir()) if child.is_dir() else []:
                        if grand.is_dir() and grand.name not in SKIP_DIRS and not grand.name.startswith("."):
                            out.append((f"{child.name}/{grand.name}", grand))
    seen: set[str] = set()
    uniq: list[tuple[str, Path]] = []
    for name, d in out:
        if not d.is_dir() or not detect(d):
            continue
        key = str(d.resolve()).lower()
        if key not in seen:
            seen.add(key)
            uniq.append((name, d))
    return uniq


# ---------------------------------------------------------------------------
# Running tools
# ---------------------------------------------------------------------------

def run(argv: list[str], cwd: Path, timeout: int = TIMEOUT_S) -> tuple[int | None, str, str]:
    exe = shutil.which(argv[0])
    if not exe and (cwd / argv[0]).is_file():
        exe = str(cwd / argv[0])
    if not exe:
        return None, "", f"{argv[0]} is not installed"
    # The engine's own virtual environment must not leak into the project's tools (uv, pip).
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONHOME")}
    try:
        proc = subprocess.run([exe, *argv[1:]], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        return None, "", f"{argv[0]} timed out after {timeout}s"
    except OSError as exc:
        return None, "", f"{argv[0]} could not start: {exc}"
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_json(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
        if start < 0:
            return None
        try:
            return json.loads(text[start:])
        except json.JSONDecodeError:
            return None


def json_stream(text: str) -> list[Any]:
    """Concatenated or line-delimited JSON values (go list -json, yarn --json, cargo outdated)."""
    dec = json.JSONDecoder()
    out: list[Any] = []
    i, n = 0, len(text or "")
    while i < n:
        while i < n and text[i] not in "{[":
            i += 1
        if i >= n:
            break
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        out.append(obj)
        i = end
    return out


def short(text: str, n: int = 220) -> str:
    t = " ".join((text or "").split())
    return t[:n]


# ---------------------------------------------------------------------------
# Declared dependencies (direct / dev), where a tool does not say
# ---------------------------------------------------------------------------

_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def python_declared(d: Path) -> dict[str, bool]:
    """{normalised name: dev?} from pyproject.toml and requirements files."""
    out: dict[str, bool] = {}

    def add(spec: str, dev: bool) -> None:
        m = _REQ_NAME.match(str(spec))
        if m:
            k = norm_name("python", m.group(1))
            out[k] = out.get(k, True) and dev

    py = d / "pyproject.toml"
    if py.is_file():
        try:
            import tomllib

            data = tomllib.loads(py.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            data = {}
        proj = data.get("project") or {}
        for s in proj.get("dependencies") or []:
            add(s, False)
        for group, specs in (proj.get("optional-dependencies") or {}).items():
            for s in specs or []:
                add(s, group.lower() in ("dev", "test", "tests", "lint", "docs"))
        for _group, specs in (data.get("dependency-groups") or {}).items():
            for s in specs or []:
                if isinstance(s, str):
                    add(s, True)
        for s in ((data.get("tool") or {}).get("uv") or {}).get("dev-dependencies") or []:
            add(s, True)
        poetry = (data.get("tool") or {}).get("poetry") or {}
        for name in poetry.get("dependencies") or {}:
            if name.lower() != "python":
                add(name, False)
        for name in poetry.get("dev-dependencies") or {}:
            add(name, True)
        for _g, grp in (poetry.get("group") or {}).items():
            for name in (grp or {}).get("dependencies") or {}:
                add(name, True)
    for req in sorted(d.glob("requirements*.txt")):
        dev = bool(re.search(r"dev|test|lint|doc", req.name, re.I))
        for line in req.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if line and not line.startswith("-"):
                add(line, dev)
    return out


def composer_dev(d: Path) -> set[str]:
    data = read_json(d / "composer.json") or {}
    return {k.lower() for k in (data.get("require-dev") or {})}


def npm_dev(d: Path) -> set[str]:
    data = read_json(d / "package.json") or {}
    return set((data.get("devDependencies") or {}).keys())


# ---------------------------------------------------------------------------
# Outdated: one function per tool -> (packages, notes)
# ---------------------------------------------------------------------------

Pkg = dict[str, Any]


def pkg(eco: str, tool: str, surface: str, d: Path, name: str, current: str | None, latest: str | None,
        wanted: str | None = None, dev: bool = False, **extra: Any) -> Pkg:
    current = (str(current).strip() or None) if current else None
    latest = (str(latest).strip() or None) if latest else None
    wanted = (str(wanted).strip() or None) if wanted else None
    if wanted and current and compare(wanted, current) <= 0:
        wanted = None
    return {"ecosystem": eco, "tool": tool, "surface": surface, "path": str(d), "name": name,
            "current": current, "wanted": wanted, "latest": latest,
            "update": update_kind(current or wanted, latest), "dev": bool(dev), **extra}


def outdated_npm(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    notes: list[str] = []
    dev_names = npm_dev(d)
    if tool == "pnpm":
        code, out, err = run(["pnpm", "outdated", "--format", "json"], d)
    elif tool == "yarn":
        code, out, err = run(["yarn", "outdated", "--json"], d)
    else:
        code, out, err = run(["npm", "outdated", "--json", "--long"], d)
    if code is None:
        return None, [f"{surface}: {tool} outdated skipped ({err})"]
    pkgs: list[Pkg] = []
    if tool == "yarn":
        tables = [o for o in json_stream(out) if isinstance(o, dict) and o.get("type") == "table"]
        if not tables:
            if code not in (0, 1) or "outdated" in (err or "").lower() and "command" in (err or "").lower():
                return None, [f"{surface}: yarn outdated gave no table (Yarn 2+ has no outdated command; use `yarn upgrade-interactive`) {short(err)}"]
            return [], notes
        for t in tables:
            head = [str(h).lower() for h in t.get("data", {}).get("head", [])]
            for row in t.get("data", {}).get("body", []):
                r = dict(zip(head, row))
                name = str(r.get("package") or "")
                if name:
                    pkgs.append(pkg("npm", tool, surface, d, name, r.get("current"), r.get("latest"), r.get("wanted"),
                                    dev=str(r.get("package type") or "").startswith("dev") or name in dev_names))
        return pkgs, notes
    data = parse_json(out)
    if data is None:
        if code == 0 and not out.strip():
            return [], notes
        return None, [f"{surface}: {tool} outdated gave no report ({short(err or out)})"]
    if isinstance(data, list):  # some pnpm versions: a list of {packageName, ...}
        data = {str(x.get("packageName") or x.get("name")): x for x in data if isinstance(x, dict)}
    if not isinstance(data, dict):
        return None, [f"{surface}: {tool} outdated gave an unexpected report"]
    if "error" in data and isinstance(data["error"], dict):
        return None, [f"{surface}: {tool} outdated failed ({short(str(data['error'].get('summary') or data['error']))})"]
    for name, info in data.items():
        for v in info if isinstance(info, list) else [info]:
            if not isinstance(v, dict):
                continue
            kind = str(v.get("type") or v.get("dependencyType") or "")
            current = v.get("current")
            if not current:
                notes.append(f"{surface}: {name} is not installed; run the install first for its current version")
            pkgs.append(pkg("npm", tool, surface, d, name, current, v.get("latest"), v.get("wanted"),
                            dev=kind.startswith("dev") or name in dev_names, deprecated=bool(v.get("isDeprecated"))))
    return pkgs, notes[:5]


def _venv_python(d: Path) -> Path | None:
    for base in (d, *d.parents[:2]):
        for v in (".venv", "venv", "env"):
            for exe in ("Scripts/python.exe", "bin/python"):
                p = base / v / exe
                if p.is_file():
                    return p
    return None


def outdated_python(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    """Asks the project's own virtual environment (never the engine's): uv when installed, else its pip."""
    notes: list[str] = []
    venv = _venv_python(d)
    data = None
    code, out, err = None, "", ""
    used = "uv"
    if shutil.which("uv"):
        code, out, err = run(["uv", "pip", "list", "--outdated", "--format", "json", *(["--python", str(venv)] if venv else [])], d)
        data = parse_json(out) if code == 0 else None
        if not isinstance(data, list) and code is not None:
            notes.append(f"{surface}: uv pip list failed ({short(err or out)})")
    if not isinstance(data, list) and venv is not None:
        used = "pip"
        code, out, err = run([str(venv), "-m", "pip", "list", "--outdated", "--format", "json", "--disable-pip-version-check"], d)
        data = parse_json(out) if code == 0 else None
    if not isinstance(data, list):
        return None, notes + [f"{surface}: no Python environment to ask (create the project's virtual environment, e.g. `uv sync`) {short(err)}".rstrip()]
    declared = python_declared(d)
    pkgs = []
    for x in data:
        if not isinstance(x, dict) or not x.get("name"):
            continue
        key = norm_name("python", str(x["name"]))
        if declared and key not in declared:
            continue  # transitive: updated through the lockfile, not planned on its own
        pkgs.append(pkg("python", used, surface, d, str(x["name"]), x.get("version"), x.get("latest_version"), dev=declared.get(key, False)))
    return pkgs, notes


def outdated_go(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    code, out, err = run(["go", "list", "-m", "-u", "-json", "all"], d)
    if code is None:
        return None, [f"{surface}: go list skipped ({err})"]
    mods = [m for m in json_stream(out) if isinstance(m, dict)]
    if code != 0 and not mods:
        return None, [f"{surface}: go list failed ({short(err)})"]
    pkgs = []
    for m in mods:
        upd = m.get("Update") or {}
        if m.get("Main") or m.get("Indirect") or not upd.get("Version"):
            continue
        pkgs.append(pkg("go", tool, surface, d, str(m.get("Path")), m.get("Version"), upd.get("Version")))
    return pkgs, []


def outdated_cargo(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    code, out, err = run(["cargo", "outdated", "--format", "json", "--root-deps-only"], d)
    if code is None:
        return None, [f"{surface}: cargo skipped ({err})"]
    docs = [o for o in json_stream(out) if isinstance(o, dict) and "dependencies" in o]
    if not docs:
        if "no such command" in (err or "").lower() or "no such subcommand" in (err or "").lower():
            return None, [f"{surface}: cargo-outdated is not installed (`cargo install cargo-outdated`)"]
        return None, [f"{surface}: cargo outdated gave no report ({short(err or out)})"]
    pkgs = []
    seen: set[str] = set()
    for doc in docs:
        for dep in doc.get("dependencies") or []:
            latest = str(dep.get("latest") or "")
            if latest in ("", "---", "Removed") or dep.get("name") in seen:
                continue
            seen.add(str(dep.get("name")))
            compat = str(dep.get("compat") or "")
            pkgs.append(pkg("cargo", tool, surface, d, str(dep.get("name")), dep.get("project"), latest,
                            compat if compat not in ("---", "Removed") else None,
                            dev=str(dep.get("kind") or "").lower().startswith("dev")))
    return pkgs, []


def outdated_pub(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    code, out, err = run([tool, "pub", "outdated", "--json"], d)
    if code is None:
        return None, [f"{surface}: {tool} pub outdated skipped ({err})"]
    data = parse_json(out)
    if not isinstance(data, dict) or "packages" not in data:
        return None, [f"{surface}: {tool} pub outdated gave no report ({short(err or out)})"]

    def ver(x: Any) -> str | None:
        return (x or {}).get("version") if isinstance(x, dict) else None

    pkgs = []
    for p in data.get("packages") or []:
        kind = str(p.get("kind") or "")
        cur, latest = ver(p.get("current")), ver(p.get("latest"))
        if kind == "transitive" or not latest or not cur or compare(latest, cur) <= 0:
            continue
        pkgs.append(pkg("pub", tool, surface, d, str(p.get("package")), cur, latest, ver(p.get("upgradable")),
                        dev=kind == "dev", discontinued=bool(p.get("isDiscontinued"))))
    return pkgs, []


_DOTNET_ROW = re.compile(r"^\s*>\s*(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$")


def outdated_dotnet(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    code, out, err = run(["dotnet", "list", "package", "--outdated", "--format", "json"], d)
    if code is None:
        return None, [f"{surface}: dotnet skipped ({err})"]
    data = parse_json(out)
    pkgs: list[Pkg] = []
    seen: set[str] = set()
    if isinstance(data, dict) and "projects" in data:
        for proj in data.get("projects") or []:
            for fw in proj.get("frameworks") or []:
                for p in fw.get("topLevelPackages") or []:
                    key = f"{proj.get('path')}::{p.get('id')}"
                    if key in seen or not p.get("latestVersion"):
                        continue
                    seen.add(key)
                    pkgs.append(pkg("nuget", tool, surface, d, str(p.get("id")), p.get("resolvedVersion") or p.get("requestedVersion"),
                                    p.get("latestVersion"), project=str(proj.get("path") or "")))
        return pkgs, []
    code, out, err = run(["dotnet", "list", "package", "--outdated"], d)
    if code is None or code != 0:
        return None, [f"{surface}: dotnet list package --outdated failed ({short(err or out)})"]
    for line in out.splitlines():
        m = _DOTNET_ROW.match(line)
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            pkgs.append(pkg("nuget", tool, surface, d, m.group(1), m.group(3), m.group(4)))
    return pkgs, []


def outdated_composer(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    code, out, err = run(["composer", "outdated", "--direct", "--format=json", "--no-interaction"], d)
    if code is None:
        return None, [f"{surface}: composer skipped ({err})"]
    data = parse_json(out)
    if not isinstance(data, dict):
        return None, [f"{surface}: composer outdated gave no report ({short(err or out)})"]
    dev = composer_dev(d)
    pkgs = []
    for p in data.get("installed") or []:
        latest = str(p.get("latest") or "").lstrip("v")
        if not latest or p.get("latest-status") == "up-to-date":
            continue
        wanted = latest if p.get("latest-status") == "semver-safe-update" else None
        pkgs.append(pkg("composer", tool, surface, d, str(p.get("name")), str(p.get("version") or "").lstrip("v"), latest, wanted,
                        dev=str(p.get("name")).lower() in dev))
    return pkgs, []


_MVN_ONE = re.compile(r"^\[INFO\]\s+([\w.\-]+:[\w.\-]+)\s*\.*\s*(\S+)\s+->\s+(\S+)\s*$")
_MVN_NAME = re.compile(r"^\[INFO\]\s+([\w.\-]+:[\w.\-]+)\s*\.*\s*$")
_MVN_VERS = re.compile(r"^\[INFO\]\s+\.*\s*(\S+)\s+->\s+(\S+)\s*$")


def outdated_maven(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    exe = "mvnw.cmd" if os.name == "nt" and (d / "mvnw.cmd").is_file() else "./mvnw" if (d / "mvnw").is_file() and os.name != "nt" else "mvn"
    code, out, err = run([exe, "-B", "versions:display-dependency-updates", "-DprocessDependencyManagement=false"], d)
    if code is None:
        return None, [f"{surface}: maven skipped ({err})"]
    if code != 0:
        return None, [f"{surface}: versions:display-dependency-updates failed ({short(out[-400:] or err)})"]
    pkgs: list[Pkg] = []
    seen: set[str] = set()
    pending: str | None = None
    for line in out.splitlines():
        m = _MVN_ONE.match(line)
        if m:
            name, cur, latest = m.groups()
        elif pending and _MVN_VERS.match(line):
            cur, latest = _MVN_VERS.match(line).groups()  # type: ignore[union-attr]
            name = pending
        else:
            nm = _MVN_NAME.match(line)
            pending = nm.group(1) if nm else None
            continue
        pending = None
        if name not in seen:
            seen.add(name)
            pkgs.append(pkg("maven", "mvn", surface, d, name, cur, latest))
    return pkgs, []


def outdated_gradle(tool: str, surface: str, d: Path) -> tuple[list[Pkg] | None, list[str]]:
    build = "".join((d / f).read_text(encoding="utf-8", errors="replace") for f in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts") if (d / f).is_file())
    if "ben-manes" not in build and "dependencyUpdates" not in build:
        return None, [f"{surface}: Gradle lists outdated dependencies only with the com.github.ben-manes.versions plugin; it is not applied"]
    exe = "gradlew.bat" if os.name == "nt" and (d / "gradlew.bat").is_file() else "./gradlew" if (d / "gradlew").is_file() and os.name != "nt" else "gradle"
    code, out, err = run([exe, "dependencyUpdates", "-DoutputFormatter=json", "-Drevision=release", "-q"], d)
    if code is None:
        return None, [f"{surface}: gradle skipped ({err})"]
    report = read_json(d / "build" / "dependencyUpdates" / "report.json")
    if not isinstance(report, dict):
        return None, [f"{surface}: gradle dependencyUpdates wrote no report ({short(err or out)})"]
    pkgs = []
    for dep in ((report.get("outdated") or {}).get("dependencies") or []):
        avail = dep.get("available") or {}
        latest = avail.get("release") or avail.get("milestone") or avail.get("integration")
        if latest:
            pkgs.append(pkg("gradle", "gradle", surface, d, f"{dep.get('group')}:{dep.get('name')}", dep.get("version"), latest))
    return pkgs, []


OUTDATED = {"npm": outdated_npm, "python": outdated_python, "go": outdated_go, "cargo": outdated_cargo, "pub": outdated_pub,
            "nuget": outdated_dotnet, "composer": outdated_composer, "maven": outdated_maven, "gradle": outdated_gradle}


# ---------------------------------------------------------------------------
# Advisories: the audit tools gate-security-scan uses, all severities
# ---------------------------------------------------------------------------

Adv = dict[str, Any]


def adv(eco: str, tool: str, surface: str, package: str, ident: str, severity: str, title: str = "",
        fixed_in: str | None = None, **extra: Any) -> Adv:
    return {"ecosystem": eco, "tool": tool, "surface": surface, "package": package, "id": ident,
            "severity": (severity or "unknown").lower(), "title": short(title, 200), "fixed_in": fixed_in or None, **extra}


def _first_patched(patched: str | None) -> str | None:
    m = re.search(r"(\d+(?:\.\d+)+[\w.\-]*)", str(patched or ""))
    return m.group(1) if m else None


def audit_npm(tool: str, surface: str, d: Path) -> tuple[list[Adv] | None, list[str]]:
    if tool == "yarn":
        code, out, err = run(["yarn", "audit", "--json"], d)
        if code is None:
            return None, [f"{surface}: yarn audit skipped ({err})"]
        found = []
        for o in json_stream(out):
            if isinstance(o, dict) and o.get("type") == "auditAdvisory":
                a = (o.get("data") or {}).get("advisory") or {}
                found.append(adv("npm", "yarn audit", surface, str(a.get("module_name")), str(a.get("github_advisory_id") or a.get("url") or a.get("id")),
                                 str(a.get("severity")), str(a.get("title") or ""), _first_patched(a.get("patched_versions"))))
        return found, []
    if tool == "pnpm":
        code, out, err = run(["pnpm", "audit", "--json"], d)
        if code is None:
            return None, [f"{surface}: pnpm audit skipped ({err})"]
        data = parse_json(out)
        if not isinstance(data, dict):
            return None, [f"{surface}: pnpm audit gave no report ({short(err or out)})"]
        return [adv("npm", "pnpm audit", surface, str(a.get("module_name") or "?"), str(a.get("github_advisory_id") or a.get("url") or a.get("id")),
                    str(a.get("severity")), str(a.get("title") or ""), _first_patched(a.get("patched_versions")))
                for a in (data.get("advisories") or {}).values()], []
    if not (d / "package-lock.json").is_file() and not (d / "npm-shrinkwrap.json").is_file():
        return None, [f"{surface}: npm audit needs a package-lock.json"]
    code, out, err = run(["npm", "audit", "--json"], d)
    if code is None:
        return None, [f"{surface}: npm audit skipped ({err})"]
    data = parse_json(out)
    if not isinstance(data, dict) or "vulnerabilities" not in data:
        return None, [f"{surface}: npm audit gave no report ({short(err or out)})"]
    found = []
    for name, v in (data.get("vulnerabilities") or {}).items():
        vias = [x for x in v.get("via") or [] if isinstance(x, dict)]
        if not vias:
            continue  # vulnerable only through another package, which has its own entry
        fix = v.get("fixAvailable")
        fixed = fix.get("version") if isinstance(fix, dict) and fix.get("name") == name else None
        for x in vias[:3]:
            found.append(adv("npm", "npm audit", surface, name, str(x.get("url") or x.get("source") or name), str(x.get("severity") or v.get("severity")),
                             str(x.get("title") or ""), fixed, range=x.get("range")))
    return found, []


def audit_python(tool: str, surface: str, d: Path) -> tuple[list[Adv] | None, list[str]]:
    reqs = sorted(d.glob("requirements*.txt"))
    targets: list[list[str]] = [["-r", r.name] for r in reqs] if reqs else [["."]]
    found = []
    for t in targets:
        code, out, err = run(["pip-audit", *t, "-f", "json", "--progress-spinner", "off"], d)
        if code is None:
            return None, [f"{surface}: pip-audit skipped ({err})"]
        data = parse_json(out)
        deps = data.get("dependencies") if isinstance(data, dict) else data
        if not isinstance(deps, list):
            return None, [f"{surface}: pip-audit gave no report ({short(err or out)})"]
        for dep in deps:
            for v in dep.get("vulns") or []:
                fixes = v.get("fix_versions") or []
                found.append(adv("python", "pip-audit", surface, str(dep.get("name")), str(v.get("id")), "high" if fixes else "unrated",
                                 str(v.get("description") or "")[:200], fixes[0] if fixes else None, aliases=v.get("aliases") or []))
    return found, []


def audit_go(tool: str, surface: str, d: Path) -> tuple[list[Adv] | None, list[str]]:
    code, out, err = run(["govulncheck", "./..."], d)
    if code is None:
        return None, [f"{surface}: govulncheck skipped ({err})"]
    if code == 0:
        return [], []
    found = []
    for block in re.split(r"(?=Vulnerability #\d+:)", out):
        m = re.search(r"Vulnerability #\d+: (GO-\d{4}-\d+)", block)
        if not m:
            continue
        mod = re.search(r"Module: (\S+)", block)
        fixed = re.search(r"Fixed in: (\S+)", block)
        found.append(adv("go", "govulncheck", surface, mod.group(1) if mod else "", m.group(1), "high", "called by this code",
                         fixed.group(1).split("@")[-1] if fixed else None))
    if not found:
        return None, [f"{surface}: govulncheck exited {code} ({short(err or out)})"]
    return found, []


def audit_cargo(tool: str, surface: str, d: Path) -> tuple[list[Adv] | None, list[str]]:
    code, out, err = run(["cargo", "audit", "--json"], d)
    if code is None:
        return None, [f"{surface}: cargo audit skipped ({err})"]
    data = parse_json(out)
    if not isinstance(data, dict) or "vulnerabilities" not in data:
        return None, [f"{surface}: cargo audit gave no report (is cargo-audit installed?)"]
    found = []
    for v in (data.get("vulnerabilities") or {}).get("list") or []:
        a = v.get("advisory") or {}
        patched = (v.get("versions") or {}).get("patched") or []
        found.append(adv("cargo", "cargo audit", surface, str((v.get("package") or {}).get("name")), str(a.get("id")),
                         "high" if patched else "unrated", str(a.get("title") or ""), _first_patched(patched[0] if patched else None)))
    return found, []


def audit_dotnet(tool: str, surface: str, d: Path) -> tuple[list[Adv] | None, list[str]]:
    code, out, err = run(["dotnet", "list", "package", "--vulnerable", "--include-transitive", "--format", "json"], d)
    if code is None:
        return None, [f"{surface}: dotnet skipped ({err})"]
    data = parse_json(out)
    if not isinstance(data, dict):
        return None, [f"{surface}: dotnet list package --vulnerable gave no report"]
    found = []
    for proj in data.get("projects") or []:
        for fw in proj.get("frameworks") or []:
            for p in (fw.get("topLevelPackages") or []) + (fw.get("transitivePackages") or []):
                for v in p.get("vulnerabilities") or []:
                    found.append(adv("nuget", "dotnet", surface, str(p.get("id")), str(v.get("advisoryurl") or p.get("id")), str(v.get("severity") or "unknown")))
    return found, []


def audit_composer(tool: str, surface: str, d: Path) -> tuple[list[Adv] | None, list[str]]:
    code, out, err = run(["composer", "audit", "--format=json", "--no-interaction"], d)
    if code is None:
        return None, [f"{surface}: composer audit skipped ({err})"]
    data = parse_json(out)
    if not isinstance(data, dict):
        return None, [f"{surface}: composer audit gave no report ({short(err or out)})"]
    found = []
    advs = data.get("advisories") or {}
    for name, items in (advs.items() if isinstance(advs, dict) else []):
        for a in items or []:
            found.append(adv("composer", "composer audit", surface, str(name), str(a.get("cve") or a.get("advisoryId")),
                             str(a.get("severity") or "unknown"), str(a.get("title") or "")))
    return found, []


AUDIT = {"npm": audit_npm, "python": audit_python, "go": audit_go, "cargo": audit_cargo, "nuget": audit_dotnet, "composer": audit_composer}


def waivers() -> dict[str, str]:
    """knowledge/security_waivers.json (shared with gate-security-scan): {waivers: [{id, reason}]}."""
    out: dict[str, str] = {}
    data = read_json(knowledge_path("security_waivers.json"))
    items = data.get("waivers") if isinstance(data, dict) else data
    for w in items or []:
        if isinstance(w, dict) and str(w.get("id") or "").strip() and str(w.get("reason") or "").strip():
            out[str(w["id"]).strip().lower()] = str(w["reason"]).strip()
    return out


def is_waived(a: Adv, w: dict[str, str]) -> bool:
    keys = [str(a.get("id") or ""), str(a.get("package") or ""), *[str(x) for x in a.get("aliases") or []]]
    for k in keys:
        k = k.lower()
        if k and any(x == k or (len(x) >= 6 and x in k) for x in w):
            return True
    return False


# ---------------------------------------------------------------------------
# Scanning a whole workspace
# ---------------------------------------------------------------------------

def scan_all(ctx: dict[str, Any], *, outdated: bool = True, audit: bool = True, only: set[str] | None = None) -> dict[str, Any]:
    packages: list[Pkg] = []
    advisories: list[Adv] = []
    notes: list[str] = []
    surf_out: list[dict[str, Any]] = []
    for name, d in surfaces(ctx):
        entry: dict[str, Any] = {"surface": name, "path": str(d), "ecosystems": []}
        for eco, tool in detect(d):
            if only and eco not in only:
                continue
            e: dict[str, Any] = {"ecosystem": eco, "tool": tool, "label": ECOSYSTEMS[eco]["label"],
                                 "manifests": [p.name for p in manifest_files(d, eco)], "outdated": None, "audited": None}
            if outdated:
                pk, nt = OUTDATED[eco](tool, name, d)
                notes += nt
                if pk is not None:
                    packages += pk
                    e["outdated"] = len(pk)
            if audit and eco in AUDIT:
                ad, nt = AUDIT[eco](tool, name, d)
                notes += nt
                if ad is not None:
                    advisories += ad
                    e["audited"] = len(ad)
            elif audit:
                notes.append(f"{name}: no audit tool for {ECOSYSTEMS[eco]['label']}; advisories not checked")
            entry["ecosystems"].append(e)
        if entry["ecosystems"]:
            surf_out.append(entry)
    w = waivers()
    for a in advisories:
        a["waived"] = is_waived(a, w)
    # Mark outdated packages that carry an advisory.
    by_key: dict[tuple[str, str, str], list[Adv]] = {}
    for a in advisories:
        by_key.setdefault((a["ecosystem"], a["surface"], norm_name(a["ecosystem"], a["package"])), []).append(a)
    for p in packages:
        hits = [a for a in by_key.get((p["ecosystem"], p["surface"], norm_name(p["ecosystem"], p["name"])), []) if not a.get("waived")]
        p["advisories"] = sorted({a["id"] for a in hits})
        fixes = [a["fixed_in"] for a in hits if a.get("fixed_in")]
        p["fixed_in"] = max(fixes, key=lambda v: vtuple(v) or (0,)) if fixes else None
    return {"surfaces": surf_out, "packages": packages, "advisories": advisories, "notes": notes}


def counts(packages: list[Pkg], advisories: list[Adv]) -> dict[str, Any]:
    by = {"patch": 0, "minor": 0, "major": 0}
    for p in packages:
        by[p["update"]] = by.get(p["update"], 0) + 1
    sev: dict[str, int] = {}
    for a in advisories:
        if not a.get("waived"):
            sev[a["severity"]] = sev.get(a["severity"], 0) + 1
    return {"outdated": len(packages), "by_update": by, "security": sum(1 for p in packages if p.get("advisories")),
            "advisories": sum(sev.values()), "by_severity": sev}


# ---------------------------------------------------------------------------
# Policy: knowledge/dependency_updates.json (rendered from the module's answers) + run inputs
# ---------------------------------------------------------------------------

def policy(ctx: dict[str, Any]) -> dict[str, Any]:
    data = read_json(knowledge_path("dependency_updates.json")) or {}
    pol = {"ignore": [str(x).strip() for x in data.get("ignore") or [] if str(x).strip()],
           "allow_major": bool(data.get("allow_major", False)),
           "max_batches": int(data.get("max_batches") or 8),
           "include_dev": bool(data.get("include_dev", True))}
    inputs = ctx.get("inputs") or {}
    majors = str(inputs.get("majors") or "").strip().lower()
    if majors.startswith("include"):
        pol["allow_major"] = True
    elif majors.startswith("skip"):
        pol["allow_major"] = False
    try:
        if inputs.get("max_batches") not in (None, ""):
            pol["max_batches"] = max(1, int(inputs["max_batches"]))
    except (TypeError, ValueError):
        pass
    extra = [x.strip() for x in re.split(r"[,\n]", str(inputs.get("ignore") or "")) if x.strip()]
    pol["ignore"] = pol["ignore"] + [x for x in extra if x not in pol["ignore"]]
    only = [x.strip().lower() for x in re.split(r"[,\s]+", str(inputs.get("ecosystems") or "")) if x.strip()]
    pol["ecosystems"] = [x for x in only if x in ECOSYSTEMS]
    return pol


def ignored_by(p: Pkg, patterns: list[str]) -> str | None:
    """The ignore pattern that matches: `name`, a glob (`@types/*`), `ecosystem:name`, or `name@major`
    (ignore only major updates of it)."""
    for raw in patterns:
        pat = raw.strip()
        major_only = pat.endswith("@major")
        if major_only:
            pat = pat[: -len("@major")]
        eco = None
        if ":" in pat and pat.split(":", 1)[0] in ECOSYSTEMS:
            eco, pat = pat.split(":", 1)
        if eco and eco != p["ecosystem"]:
            continue
        name = p["name"]
        if fnmatch.fnmatchcase(name.lower(), pat.lower()):
            if major_only and p["update"] != "major":
                continue
            return raw
    return None


# ---------------------------------------------------------------------------
# Snapshots and resolved versions (batch start / verify / settle)
# ---------------------------------------------------------------------------

def sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def batch_dir(run_dir: Path, batch_id: str) -> Path:
    return run_dir / "deps" / "batches" / batch_id


def batch_state(run_dir: Path, batch_id: str) -> dict[str, Any]:
    return read_json(batch_dir(run_dir, batch_id) / "state.json") or {}


def save_state(run_dir: Path, batch_id: str, **fields: Any) -> dict[str, Any]:
    st = batch_state(run_dir, batch_id)
    st.update(fields)
    st["at"] = now()
    write_json(batch_dir(run_dir, batch_id) / "state.json", st)
    return st


def snapshot(run_dir: Path, batch_id: str, folders: list[Path]) -> list[dict[str, Any]]:
    """Copy every manifest and lockfile of these folders into the batch's `before/` folder."""
    base = batch_dir(run_dir, batch_id) / "before"
    files = []
    for i, d in enumerate(folders):
        for f in manifest_files(d):
            rel = f.relative_to(d).as_posix()
            dst = base / str(i) / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
            files.append({"path": str(f), "copy": str(dst), "sha256": sha(f)})
    return files


def changed_files(files: list[dict[str, Any]]) -> list[str]:
    return [f["path"] for f in files if sha(Path(f["path"])) != f.get("sha256")]


def restore(files: list[dict[str, Any]]) -> list[str]:
    """Put every snapshotted file back as it was; returns the files that changed."""
    done = []
    for f in files:
        src, dst = Path(f["copy"]), Path(f["path"])
        if src.is_file() and sha(dst) != f.get("sha256"):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            done.append(str(dst))
    return done


REINSTALL = {
    "npm": ["npm", "install", "--no-audit", "--no-fund"], "pnpm": ["pnpm", "install", "--frozen-lockfile"],
    "yarn": ["yarn", "install", "--frozen-lockfile"], "uv": ["uv", "sync"], "pip": [], "go": ["go", "mod", "download"],
    "cargo": ["cargo", "fetch"], "flutter": ["flutter", "pub", "get"], "dart": ["dart", "pub", "get"],
    "dotnet": ["dotnet", "restore"], "composer": ["composer", "install", "--no-interaction"], "mvn": [], "gradle": [],
}


def reinstall(d: Path, tool: str) -> str:
    """Bring the installed packages back in line with the restored manifest and lockfile."""
    argv = REINSTALL.get(tool) or []
    if tool in ("uv", "pip"):
        if (d / "uv.lock").is_file() and shutil.which("uv"):
            argv = ["uv", "sync"]
        else:
            reqs = sorted(d.glob("requirements*.txt"))
            src = [x for r in reqs for x in ("-r", r.name)] or (["-r", "pyproject.toml"] if (d / "pyproject.toml").is_file() else [])
            venv = _venv_python(d)
            if src and shutil.which("uv") and venv is not None:
                argv = ["uv", "pip", "install", "--python", str(venv), *src]
            elif src and venv is not None:
                argv = [str(venv), "-m", "pip", "install", *src]
            else:
                argv = []
    if not argv:
        return f"{d.name}: reinstall by hand with {tool}"
    code, out, err = run(argv, d, timeout=1800)
    if code == 0:
        return f"{d.name}: {' '.join(argv)} ok"
    return f"{d.name}: {' '.join(argv)} failed ({short(err or out)})"


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def resolved_version(eco: str, d: Path, name: str) -> str | None:
    """The version of `name` the project now resolves to, read from its lockfile (or manifest)."""
    n = re.escape(name)
    if eco == "npm":
        lock = read_json(d / "package-lock.json") or read_json(d / "npm-shrinkwrap.json")
        if isinstance(lock, dict):
            p = (lock.get("packages") or {}).get(f"node_modules/{name}") or (lock.get("dependencies") or {}).get(name)
            if isinstance(p, dict) and p.get("version"):
                return str(p["version"])
        text = _read(d / "pnpm-lock.yaml")
        m = re.search(rf"\n\s+'?{n}'?:\n\s+specifier: [^\n]*\n\s+version: ([^\s(]+)", text)
        if m:
            return m.group(1)
        text = _read(d / "yarn.lock")
        m = re.search(rf'(?m)^"?{n}@[^\n]*:\n\s+version:? "?([^"\s]+)"?', text)
        if m:
            return m.group(1)
        spec = ((read_json(d / "package.json") or {}).get("dependencies") or {}) | ((read_json(d / "package.json") or {}).get("devDependencies") or {})
        return str(spec.get(name)).lstrip("^~=") if spec.get(name) else None
    if eco == "python":
        key = norm_name("python", name)
        for lockname in ("uv.lock", "poetry.lock", "pdm.lock"):
            text = _read(d / lockname)
            for m in re.finditer(r'\[\[package\]\]\s*\nname = "([^"]+)"\s*\nversion = "([^"]+)"', text):
                if norm_name("python", m.group(1)) == key:
                    return m.group(2)
        for f in [d / "pyproject.toml", *sorted(d.glob("requirements*.txt"))]:
            for m in re.finditer(r'["\']?([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(==|>=|~=|===)\s*([0-9][^"\',;\s]*)', _read(f)):
                if norm_name("python", m.group(1)) == key:
                    return m.group(3)
        return None
    if eco == "go":
        m = re.search(rf"(?m)^\s*(?:require\s+)?{n}\s+(v[^\s/]+)", _read(d / "go.mod"))
        return m.group(1) if m else None
    if eco == "cargo":
        vers = [m.group(1) for m in re.finditer(rf'\[\[package\]\]\s*\nname = "{n}"\s*\nversion = "([^"]+)"', _read(d / "Cargo.lock"))]
        return max(vers, key=lambda v: vtuple(v) or (0,)) if vers else None
    if eco == "pub":
        m = re.search(rf'(?ms)^  {n}:\n.*?^    version: "?([^"\s]+)"?', _read(d / "pubspec.lock"))
        return m.group(1) if m else None
    if eco == "composer":
        lock = read_json(d / "composer.lock") or {}
        for p in (lock.get("packages") or []) + (lock.get("packages-dev") or []):
            if str(p.get("name")).lower() == name.lower():
                return str(p.get("version") or "").lstrip("v") or None
        return None
    if eco == "nuget":
        for f in [*d.glob("*.csproj"), *d.glob("*.fsproj"), *d.glob("*.vbproj"), d / "Directory.Packages.props"]:
            m = re.search(rf'<Package(?:Reference|Version)\s+Include="{n}"\s+Version="([^"]+)"', _read(f), re.I)
            if m:
                return m.group(1)
        return None
    if eco in ("maven", "gradle"):
        group, _, art = name.partition(":")
        if eco == "maven":
            m = re.search(rf"<artifactId>{re.escape(art)}</artifactId>\s*<version>([^<$]+)</version>", _read(d / "pom.xml"))
            return m.group(1).strip() if m else None
        text = "".join(_read(d / f) for f in ("build.gradle", "build.gradle.kts", "gradle/libs.versions.toml"))
        m = re.search(rf"{re.escape(group)}:{re.escape(art)}:([\w.\-]+)", text)
        return m.group(1) if m else None
    return None


# ---------------------------------------------------------------------------
# Planning batches by risk
# ---------------------------------------------------------------------------

UPDATE_HINTS = {
    "npm": "npm install <name>@<target> (-D for dev dependencies); keep the range style package.json already uses",
    "pnpm": "pnpm add <name>@<target> (-D for dev dependencies)",
    "yarn": "yarn add <name>@<target> (--dev for dev dependencies) or yarn upgrade <name>@<target>",
    "uv": "edit the requirement in pyproject.toml, then uv lock --upgrade-package <name> && uv sync",
    "pip": "edit the pin in requirements*.txt or pyproject.toml, then reinstall into the project's environment",
    "go": "go get <name>@<target> && go mod tidy",
    "cargo": "cargo update -p <name> --precise <target> (edit Cargo.toml first when the requirement excludes it)",
    "flutter": "flutter pub upgrade <name> (--major-versions for a major), or edit pubspec.yaml then flutter pub get",
    "dart": "dart pub upgrade <name> (--major-versions for a major), or edit pubspec.yaml then dart pub get",
    "dotnet": "dotnet add <project> package <name> --version <target>",
    "composer": "composer require <name>:^<target> (--dev for dev dependencies) -W",
    "mvn": "change the version in pom.xml (or its property); mvn -B versions:use-dep-version can do it",
    "gradle": "change the version in the build file or gradle/libs.versions.toml",
}


def _slug(s: str, n: int = 24) -> str:
    return (re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:n].strip("-")) or "x"


def plan_batches(data: dict[str, Any], pol: dict[str, Any]) -> dict[str, Any]:
    """Group outdated packages into update batches, riskiest-to-skip first:

    1. security fixes per ecosystem and surface (a fix that needs a major goes alone, even when majors
       are off: a known vulnerability outweighs the upgrade risk),
    2. patch and minor updates per ecosystem and surface,
    3. each major update alone (only when majors are allowed; otherwise the newest version within the
       current range when there is one, else skipped with the reason).
    Ignored packages and batches beyond ``max_batches`` are listed as skipped, with why."""
    skipped: list[dict[str, Any]] = []
    sec: dict[tuple[str, str], list[dict[str, Any]]] = {}
    minor: dict[tuple[str, str], list[dict[str, Any]]] = {}
    majors: list[tuple[dict[str, Any], dict[str, Any]]] = []
    meta: dict[tuple[str, str], dict[str, Any]] = {}

    def entry(p: dict[str, Any], target: str, update: str, **kw: Any) -> dict[str, Any]:
        return {"name": p["name"], "current": p.get("current"), "target": target, "latest": p.get("latest"), "update": update,
                "dev": bool(p.get("dev")), "advisories": list(p.get("advisories") or []), **kw}

    def skip(p: dict[str, Any], reason: str) -> None:
        skipped.append({"ecosystem": p["ecosystem"], "surface": p["surface"], "name": p["name"], "current": p.get("current"),
                        "latest": p.get("latest"), "update": p.get("update"), "reason": reason})

    for p in data.get("packages") or []:
        key = (p["ecosystem"], p["surface"])
        meta.setdefault(key, {"tool": p.get("tool"), "path": p.get("path")})
        hit = ignored_by(p, pol.get("ignore") or [])
        if hit:
            skip(p, f"on the ignore list ({hit})")
            continue
        if p.get("dev") and not pol.get("include_dev", True) and not p.get("advisories"):
            skip(p, "development dependency; this factory updates only runtime dependencies")
            continue
        if not p.get("latest"):
            skip(p, "the tool reported no newer version")
            continue
        wanted = p.get("wanted")
        if p.get("advisories"):
            fixed = p.get("fixed_in")
            # The smallest safe step: the newest in-range version when it already carries the fix.
            if p["update"] == "major" and wanted and (not fixed or compare(wanted, fixed) >= 0):
                sec.setdefault(key, []).append(entry(p, wanted, update_kind(p.get("current"), wanted), security=True))
            elif p["update"] == "major":
                majors.append((p, entry(p, p["latest"], "major", security=True, needs_major=not pol.get("allow_major"))))
            else:
                sec.setdefault(key, []).append(entry(p, p["latest"], p["update"], security=True))
            continue
        if p["update"] == "major":
            if pol.get("allow_major"):
                majors.append((p, entry(p, p["latest"], "major")))
            elif wanted and update_kind(p.get("current"), wanted) != "major":
                minor.setdefault(key, []).append(entry(p, wanted, update_kind(p.get("current"), wanted), held_major=p["latest"]))
                skip(p, f"major update to {p['latest']} held back: majors are off for this factory (updated within range to {wanted} instead)")
            else:
                skip(p, "major update; majors are off for this factory (allow major updates in the module's answers or the run's options)")
            continue
        minor.setdefault(key, []).append(entry(p, p["latest"], p["update"]))

    # Advisories on packages that are not direct dependencies: fixed through the lockfile.
    listed = {(p["ecosystem"], p["surface"], norm_name(p["ecosystem"], p["name"])) for p in data.get("packages") or []}
    trans: dict[tuple[str, str, str], dict[str, Any]] = {}
    for a in data.get("advisories") or []:
        k = (a["ecosystem"], a["surface"], norm_name(a["ecosystem"], a.get("package") or ""))
        if a.get("waived") or not a.get("package") or k in listed:
            continue
        if ignored_by({"ecosystem": a["ecosystem"], "name": a["package"], "update": "patch"}, pol.get("ignore") or []):
            continue
        t = trans.setdefault(k, {"name": a["package"], "current": None, "target": a.get("fixed_in"), "latest": None, "update": "patch",
                                 "dev": False, "advisories": [], "security": True, "transitive": True})
        t["advisories"] = sorted(set(t["advisories"]) | {a["id"]})
        if a.get("fixed_in") and (not t["target"] or compare(a["fixed_in"], t["target"]) > 0):
            t["target"] = a["fixed_in"]
    for (eco, surface, _n), t in trans.items():
        if t["target"]:
            sec.setdefault((eco, surface), []).append(t)
        meta.setdefault((eco, surface), {"tool": next((s["tool"] for s in _eco_entries(data, eco, surface)), eco), "path": next((s["path"] for s in _eco_entries(data, eco, surface)), None)})

    multi_surface = len({s for (_e, s) in meta}) > 1
    batches: list[dict[str, Any]] = []

    def where(eco: str, surface: str) -> str:
        return f"{ECOSYSTEMS[eco]['label']}" + (f" in {surface}" if multi_surface else "")

    def major_batch(p: dict[str, Any], e: dict[str, Any]) -> dict[str, Any]:
        return {"kind": "security" if e.get("security") else "major", "ecosystem": p["ecosystem"], "surface": p["surface"], "packages": [e],
                "title": f"Major update: {p['name']} {p.get('current') or '?'} to {e['target']}" + (" (security fix)" if e.get("security") else "")}

    for (eco, surface), items in sorted(sec.items()):
        batches.append({"kind": "security", "ecosystem": eco, "surface": surface, "packages": sorted(items, key=lambda x: x["name"]),
                        "title": f"Security fixes: {where(eco, surface)}"})
    # Security fixes that need a major come right after the other security fixes, each alone.
    majors.sort(key=lambda pe: (not pe[1].get("security"), not pe[1]["dev"], pe[0]["ecosystem"], pe[0]["name"]))
    batches += [major_batch(p, e) for p, e in majors if e.get("security")]
    for (eco, surface), items in sorted(minor.items()):
        batches.append({"kind": "minor", "ecosystem": eco, "surface": surface, "packages": sorted(items, key=lambda x: x["name"]),
                        "title": f"Patch and minor updates: {where(eco, surface)}"})
    # Ordinary majors last, development dependencies first (they break less for users).
    batches += [major_batch(p, e) for p, e in majors if not e.get("security")]

    limit = max(1, int(pol.get("max_batches") or 8))
    kept, over = batches[:limit], batches[limit:]
    for b in over:
        for e in b["packages"]:
            skipped.append({"ecosystem": b["ecosystem"], "surface": b["surface"], "name": e["name"], "current": e.get("current"),
                            "latest": e.get("latest"), "update": e.get("update"),
                            "reason": f"over this run's limit of {limit} batch{'es' if limit != 1 else ''}; it is planned again next run"})
    items_out = []
    for i, b in enumerate(kept, 1):
        m = meta.get((b["ecosystem"], b["surface"])) or {}
        tool = m.get("tool") or b["ecosystem"]
        subject = b["packages"][0]["name"] if len(b["packages"]) == 1 and b["kind"] != "minor" else b["ecosystem"]
        has_major = any(e["update"] == "major" for e in b["packages"])
        items_out.append({
            "id": f"{i:02d}-{b['kind']}-{_slug(subject)}" + (f"-{_slug(b['surface'], 12)}" if multi_surface else ""),
            "title": b["title"], "kind": b["kind"], "risk": "high" if has_major else "medium" if b["kind"] == "security" else "low",
            "ecosystem": b["ecosystem"], "tool": tool, "surface": b["surface"], "path": m.get("path"),
            "packages": b["packages"], "hint": UPDATE_HINTS.get(tool, ""),
        })
    return {"generated_at": now(), "policy": pol, "items": items_out, "skipped": skipped,
            "counts": {"batches": len(items_out), "packages": sum(len(b["packages"]) for b in items_out), "skipped": len(skipped)}}


def _eco_entries(data: dict[str, Any], eco: str, surface: str) -> list[dict[str, Any]]:
    out = []
    for s in data.get("surfaces") or []:
        if s.get("surface") == surface:
            for e in s.get("ecosystems") or []:
                if e.get("ecosystem") == eco:
                    out.append({"tool": e.get("tool"), "path": s.get("path")})
    return out


# ---------------------------------------------------------------------------
# Batch bookkeeping shared by batch_start, verify and settle
# ---------------------------------------------------------------------------

def surface_dir(ctx: dict[str, Any], item: dict[str, Any]) -> Path | None:
    from _common import remap_to_worktree  # noqa: PLC0415

    raw = str(item.get("path") or ctx.get("workspace") or "")
    if not raw:
        return None
    p = Path(remap_to_worktree(raw, ctx["run_dir"])) if ctx.get("run_dir") else Path(raw)
    return p if p.is_dir() else None


PHASE_WORDS = {"batch_floor": "the regression floor", "batch_verify": "the check that the manifest and lockfile changed as planned",
               "batch_start": "the snapshot of the manifests", "apply_batch": "the updater"}


def humanize_reason(text: str) -> str:
    m = re.match(r"^gate (\w+) (?:still failing after (\d+) retr(?:y|ies)|failed): ?(.*)$", text, re.S)
    if not m:
        return text
    what = PHASE_WORDS.get(m.group(1), m.group(1).replace("_", " "))
    when = f" after {m.group(2)} retr{'y' if m.group(2) == '1' else 'ies'}" if m.group(2) else ""
    return f"{what[0].upper()}{what[1:]} still failed{when}: {m.group(3)}"


def item_error(run_dir: Path, batch_id: str) -> str | None:
    """Why the loop gave up on a batch, as the engine recorded it in run_state.json, in words."""
    st = read_json(run_dir / "run_state.json") or {}
    best = None
    for rec in (st.get("phases") or {}).values():
        if isinstance(rec, dict) and rec.get("item") == batch_id and rec.get("error"):
            if rec.get("status") == "failed" or best is None:
                best = str(rec["error"])
    return humanize_reason(best) if best else None


def settle_unverified(run_dir: Path, ctx: dict[str, Any], exclude: str | None = None) -> list[dict[str, Any]]:
    """Revert every batch that started but did not verify: restore its manifests and lockfiles,
    reinstall, and record it as reverted with the reason."""
    out = []
    root = run_dir / "deps" / "batches"
    if not root.is_dir():
        return out
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        bid = d.name
        if bid == exclude:
            continue
        st = batch_state(run_dir, bid)
        if st.get("status") != "started":
            continue
        restored = restore(st.get("files") or [])
        notes = []
        if restored and st.get("surface_path") and Path(st["surface_path"]).is_dir():
            notes.append(reinstall(Path(st["surface_path"]), str(st.get("tool") or "")))
        reason = item_error(run_dir, bid) or "the batch did not pass its checks"
        save_state(run_dir, bid, status="reverted", reason=reason, restored=restored, reinstall=notes)
        out.append({"id": bid, "reason": reason, "restored": restored, "reinstall": notes})
    return out
