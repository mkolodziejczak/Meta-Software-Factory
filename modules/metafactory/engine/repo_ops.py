"""Operations on the metafactory repository: presets and saved profiles, harvest branches,
the kernel, module versions, an upgrade preview, and running commands for jobs.

Every function takes the repository root explicitly, so tests can use a throwaway repository.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import yaml


def git(repo: Path, *args: str, timeout: int = 60) -> tuple[int, str]:
    try:
        proc = subprocess.run(["git", "-c", "core.quotepath=false", "-c", "user.name=Metafactory", "-c", "user.email=metafactory@localhost",
                               "-c", "commit.gpgsign=false", "-C", str(repo), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return proc.returncode, proc.stdout if proc.returncode == 0 else (proc.stderr.strip() or proc.stdout.strip())


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


SAFE = re.compile(r"[^a-z0-9-]+")


def safe_name(name: str) -> str:
    return SAFE.sub("-", name.lower()).strip("-")[:60] or "profile"


# ---------------------------------------------------------------------------
# Presets (metafactory/presets, versioned) and saved profiles (.msf/profiles, local)
# ---------------------------------------------------------------------------


def presets_dir(repo: Path) -> Path:
    return repo / "metafactory" / "presets"


def saved_dir(repo: Path) -> Path:
    return repo / ".msf" / "profiles"


def _summary(profile: dict[str, Any], catalog) -> dict[str, Any]:
    from msf.catalog import CatalogError  # noqa: PLC0415
    from msf.model import Profile  # noqa: PLC0415

    try:
        prof = Profile.model_validate(profile)
        mods = catalog.resolve(prof)
    except (CatalogError, ValueError) as exc:
        return {"ok": False, "error": str(exc)[:400]}
    titles = {m.id: m.spec.title for m in mods}
    pick = lambda cat: [titles[m.id] for m in mods if m.spec.category == cat]  # noqa: E731
    return {"ok": True, "modules": len(mods), "situation": prof.situation,
            "workspaces": [{"id": w.id, "shape": w.shape, "stack": w.stack} for w in prof.workspaces],
            "workflows": pick("workflow"), "checks": pick("quality-gate"), "integrations": pick("integration"),
            "autonomy": pick("autonomy"), "features": pick("feature"), "extras": pick("extra")}


def presets(repo: Path, catalog) -> list[dict[str, Any]]:
    out = []
    for source, d in (("preset", presets_dir(repo)), ("saved", saved_dir(repo))):
        for p in sorted(d.glob("*.yaml")) if d.is_dir() else []:
            try:
                data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError as exc:
                out.append({"id": p.stem, "source": source, "title": p.stem, "description": "", "profile": {}, "summary": {"ok": False, "error": str(exc)}})
                continue
            out.append({"id": p.stem, "source": source, "title": data.get("title") or p.stem, "description": data.get("description") or "",
                        "profile": data, "summary": _summary(data, catalog), "path": str(p),
                        "updated_at": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()})
    return out


def save_profile(repo: Path, name: str, profile: dict[str, Any]) -> Path:
    d = saved_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{safe_name(name)}.yaml"
    f.write_text(yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return f


def delete_profile(repo: Path, name: str) -> bool:
    f = saved_dir(repo) / f"{safe_name(name)}.yaml"
    if f.exists():
        f.unlink()
        return True
    return False


# ---------------------------------------------------------------------------
# Ports: a free one for a new factory
# ---------------------------------------------------------------------------


def _listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.15)
        return s.connect_ex(("127.0.0.1", port)) == 0


def suggest_port(used: set[int], start: int = 8711) -> int:
    p = start
    while p in used or _listening(p):
        p += 1
    return p


# ---------------------------------------------------------------------------
# Module versions
# ---------------------------------------------------------------------------

VERSION_RE = re.compile(r"^version:\s*['\"]?([0-9]+(?:\.[0-9]+){0,2})['\"]?", re.M)


def bump(version: str, part: str = "patch") -> str:
    nums = [int(x) for x in (version or "0.1.0").split(".")[:3] if x.isdigit()]
    while len(nums) < 3:
        nums.append(0)
    if part == "major":
        nums = [nums[0] + 1, 0, 0]
    elif part == "minor":
        nums = [nums[0], nums[1] + 1, 0]
    else:
        nums[2] += 1
    return ".".join(map(str, nums))


def bump_module(module_dir: Path, part: str = "patch") -> dict[str, str]:
    f = module_dir / "module.yaml"
    text = f.read_text(encoding="utf-8")
    m = VERSION_RE.search(text)
    if not m:
        old = "0.1.0"
        new = bump(old, part)
        text = re.sub(r"^(id:.*\n)", rf"\g<1>version: {new}\n", text, count=1, flags=re.M)
    else:
        old = m.group(1)
        new = bump(old, part)
        text = text[: m.start(1)] + new + text[m.end(1):]
    f.write_text(text, encoding="utf-8")
    return {"from": old, "to": new}


# ---------------------------------------------------------------------------
# Harvest branches: worktrees under .msf/harvest
# ---------------------------------------------------------------------------


def _worktrees(repo: Path) -> list[dict[str, str]]:
    code, out = git(repo, "worktree", "list", "--porcelain")
    if code != 0:
        return []
    items, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur:
                items.append(cur)
            cur = {}
            continue
        k, _, v = line.partition(" ")
        cur[k] = v
    return items


def base_branch(repo: Path) -> str:
    wts = _worktrees(repo)
    if wts and wts[0].get("branch"):
        return wts[0]["branch"].removeprefix("refs/heads/")
    code, out = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    return out.strip() if code == 0 else "HEAD"


def tests_state_file(repo: Path) -> Path:
    return repo / ".msf" / "harvest-tests.json"


def tests_state(repo: Path) -> dict[str, Any]:
    f = tests_state_file(repo)
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except ValueError:
        return {}


def record_tests(repo: Path, branch: str, head: str, passed: bool, summary: str) -> None:
    data = tests_state(repo)
    data[branch] = {"head": head, "passed": passed, "summary": summary, "at": now()}
    f = tests_state_file(repo)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=1), encoding="utf-8")


def harvests(repo: Path) -> dict[str, Any]:
    root = (repo / ".msf" / "harvest").resolve()
    base = base_branch(repo)
    state = tests_state(repo)
    out = []
    for wt in _worktrees(repo):
        p = Path(wt.get("worktree", ""))
        try:
            inside = root in p.resolve().parents
        except OSError:
            inside = False
        if not inside or not wt.get("branch"):
            continue
        branch = wt["branch"].removeprefix("refs/heads/")
        head = wt.get("HEAD", "")
        commits = []
        code, log = git(repo, "log", "--format=%h%x1f%s%x1f%aI%x1f%b%x1e", f"{base}..{branch}", "-20")
        if code == 0:
            for rec in log.split("\x1e"):
                rec = rec.strip("\n")
                if not rec.strip():
                    continue
                sha, subject, at, body = (rec.split("\x1f") + ["", "", "", ""])[:4]
                commits.append({"sha": sha, "subject": subject, "at": at, "body": body.strip()})
        files = _diff_files(repo, f"{base}...{branch}")
        source = next((c["subject"].removeprefix("Harvest from ").strip() for c in reversed(commits) if c["subject"].startswith("Harvest from ")), None)
        t = state.get(branch)
        tests = {**t, "current": t.get("head") == head} if t else None
        out.append({"branch": branch, "path": str(p), "head": head, "commits": commits, "files": files, "source": source,
                    "tests": tests, "mergeable": bool(tests and tests["current"] and tests["passed"]), "exists": p.exists()})
    return {"base": base, "harvests": out}


def _diff_files(repo: Path, rng: str) -> list[dict[str, Any]]:
    code, num = git(repo, "diff", "--numstat", rng)
    code2, names = git(repo, "diff", "--name-status", rng)
    status = {}
    if code2 == 0:
        for line in names.splitlines():
            st, _, rel = line.partition("\t")
            status[rel.split("\t")[-1]] = {"A": "added", "D": "deleted"}.get(st[:1], "modified")
    files = []
    if code == 0:
        for line in num.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            a, d, rel = parts[0], parts[1], parts[-1]
            files.append({"path": rel, "status": status.get(rel, "modified"), "additions": int(a) if a.isdigit() else 0,
                          "deletions": int(d) if d.isdigit() else 0, "binary": a == "-"})
    return files


def find_harvest(repo: Path, branch: str) -> dict[str, Any]:
    h = next((x for x in harvests(repo)["harvests"] if x["branch"] == branch), None)
    if h is None:
        raise LookupError(f"no harvest branch {branch!r}")
    return h


def harvest_diff(repo: Path, branch: str) -> str:
    find_harvest(repo, branch)
    return git(repo, "diff", f"{base_branch(repo)}...{branch}")[1][:400000]


def merge_harvest(repo: Path, branch: str) -> dict[str, Any]:
    h = find_harvest(repo, branch)
    if not h["mergeable"]:
        return {"merged": False, "error": "Run the catalog tests on this branch first; it can be merged once they pass on its latest commit."}
    code, dirty = git(repo, "status", "--porcelain", "--untracked-files=no")
    if code != 0 or dirty.strip():
        return {"merged": False, "error": "The repository has uncommitted changes. Commit or stash them, then merge."}
    code, out = git(repo, "merge", "--no-ff", "-m", f"Merge harvest branch {branch}", branch)
    if code != 0:
        git(repo, "merge", "--abort")
        return {"merged": False, "error": f"The merge stopped on conflicts and was undone: {out[-800:]}"}
    return {"merged": True, "into": base_branch(repo)}


def discard_harvest(repo: Path, branch: str) -> dict[str, Any]:
    h = find_harvest(repo, branch)
    code, out = git(repo, "worktree", "remove", "--force", h["path"])
    if code != 0 and Path(h["path"]).exists():
        return {"discarded": False, "error": out}
    git(repo, "worktree", "prune")
    code, out = git(repo, "branch", "-D", branch)
    state = tests_state(repo)
    if branch in state:
        state.pop(branch)
        tests_state_file(repo).write_text(json.dumps(state, indent=1), encoding="utf-8")
    return {"discarded": True, "branch_deleted": code == 0}


# ---------------------------------------------------------------------------
# Kernel
# ---------------------------------------------------------------------------


def kernel_info(repo: Path, registry: list[dict[str, Any]], current: dict[str, str]) -> dict[str, Any]:
    k = repo / "kernel"
    upstream = (k / "UPSTREAM.md").read_text(encoding="utf-8") if (k / "UPSTREAM.md").exists() else ""
    changes = []
    code, out = git(repo, "log", "--format=%h%x1f%s%x1f%aI%x1f%an", "-25", "--", "kernel/")
    if code == 0:
        for line in out.splitlines():
            sha, subject, at, author = (line.split("\x1f") + ["", "", "", ""])[:4]
            changes.append({"sha": sha, "subject": subject, "at": at, "author": author})
    code, dirty = git(repo, "status", "--porcelain", "--", "kernel/")
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for e in registry:
        if not (Path(e["path"]) / "factory.lock").exists():
            continue
        kv = e.get("kernel") or {}
        try:
            kv = json.loads((Path(e["path"]) / "factory.lock").read_text(encoding="utf-8")).get("kernel") or kv
        except (OSError, ValueError):
            pass
        g = groups.setdefault((kv.get("version", "?"), kv.get("hash", "?")), {"version": kv.get("version", "?"), "hash": kv.get("hash", "?"),
                                                                            "current": kv.get("hash") == current.get("hash"), "factories": []})
        g["factories"].append({"key": e.get("key", e["id"]), "name": e.get("name") or e["id"], "kind": e.get("kind", "factory")})
    return {**current, "path": str(k), "upstream": upstream, "changes": changes,
            "uncommitted": [ln[3:] for ln in dirty.splitlines() if ln.strip()] if code == 0 else [],
            "by_version": sorted(groups.values(), key=lambda g: (not g["current"], [-int(x) if x.isdigit() else 0 for x in g["version"].split(".")]))}


# ---------------------------------------------------------------------------
# Upgrade preview: what would arrive, what was changed locally, where they meet
# ---------------------------------------------------------------------------


def upgrade_preview(factory: Path, catalog, local: list[dict[str, Any]], log: Callable[[str], None] = print) -> dict[str, Any]:
    from msf.assemble import assemble  # noqa: PLC0415
    from msf.lifecycle import drift  # noqa: PLC0415
    from msf.model import Profile  # noqa: PLC0415

    d = drift(factory, catalog)
    if not d["behind"]:
        return {"status": "up-to-date", "drift": d, "incoming": [], "local": [c["path"] for c in local], "overlap": []}
    lock = json.loads((factory / "factory.lock").read_text(encoding="utf-8"))
    prof = Profile.model_validate(lock["profile"])
    tmp = Path(tempfile.mkdtemp(prefix="msf-upgrade-preview-"))
    try:
        log("generating the factory again from the current kernel and catalog (nothing is changed) …")
        res = assemble(prof, tmp / "f", catalog)
        old, new = lock.get("files", {}), {k: v.model_dump() for k, v in res.lock.files.items()}
        incoming = []
        for rel in sorted(set(old) | set(new)):
            if rel in ("factory.lock",):
                continue
            a, b = old.get(rel), new.get(rel)
            if a and not b:
                incoming.append({"path": rel, "change": "removed", "origin": a.get("origin")})
            elif b and not a:
                incoming.append({"path": rel, "change": "added", "origin": b.get("origin")})
            elif a and b and a.get("sha256") != b.get("sha256"):
                incoming.append({"path": rel, "change": "changed", "origin": b.get("origin")})
        local_paths = [c["path"] for c in local]
        overlap = sorted(set(local_paths) & {i["path"] for i in incoming})
        log(f"{len(incoming)} files would change; {len(local_paths)} changed locally; {len(overlap)} in both")
        return {"status": "dry-run", "drift": d, "incoming": incoming, "local": local_paths, "overlap": overlap}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# Running a command for a job, its output streamed into the job's log
# ---------------------------------------------------------------------------


def clean_env() -> dict[str, str]:
    """The environment for a command run on another project: without this app's virtual environment,
    Python path and factory settings, so ``uv run`` there uses that project's own environment."""
    drop = ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT")
    return {k: v for k, v in os.environ.items() if k not in drop and not k.startswith(("FACTORY_", "SWARM_"))}


def stream(cmd: list[str], cwd: Path, log: Callable[[str], None], timeout: int = 1800) -> tuple[int, list[str]]:
    exe = shutil.which(cmd[0]) or cmd[0]
    lines: list[str] = []
    proc = subprocess.Popen([exe, *cmd[1:]], cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1, env=clean_env())
    assert proc.stdout is not None
    start = datetime.now()
    for line in proc.stdout:
        line = line.rstrip("\n")
        lines.append(line)
        log(line)
        if (datetime.now() - start).total_seconds() > timeout:
            proc.kill()
            log(f"stopped after {timeout} s")
            break
    return proc.wait(), lines
