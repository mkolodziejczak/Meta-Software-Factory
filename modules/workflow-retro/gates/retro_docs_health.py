# /// script
# requires-python = ">=3.12"
# ///
"""Retro, step 2: is the factory's knowledge still true to the code? Advisory: always passes.

Checks, deterministically:
- **configure age**: when Configure last wrote ``knowledge/`` (``configured.json``) and how many
  commits each repository received since;
- **build commands**: every ``cwd`` in ``knowledge/build_status.json`` still exists;
- **codebase map**: runs ``explore_freshness.py`` when this factory has it (``knowledge/codebase``);
- **broken references**: file paths quoted in ``knowledge/*.md`` that no longer exist;
- **past recommendations**: what earlier retros (``knowledge/retros/*/recommendations.json``)
  recommended, for the follow-up.

Writes ``retro/docs_health.json`` into the run folder and sets ``vars.knowledge_stale``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FACTORY = Path(__file__).resolve().parent.parent
KNOWLEDGE = FACTORY / "knowledge"
PROJECT = FACTORY.parent
STALE_COMMITS = 20


def emit(passed: bool, reason: str, detail: dict | None = None, artifacts: dict | None = None, vars: dict | None = None) -> None:  # noqa: A002
    print(json.dumps({"passed": passed, "reason": reason, "detail": detail or {}, "artifacts": artifacts or {},
                      "vars": vars or {}}, default=str), flush=True)
    sys.exit(0)


def read_json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return None


def git(repo: Path, *args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return p.returncode, (p.stdout or "").strip()


def git_root(path: Path) -> Path | None:
    rc, out = git(path, "rev-parse", "--show-toplevel")
    return Path(out).resolve() if rc == 0 and out else None


raw = os.environ.get("SWARM_GATE_CONTEXT")
ctx = json.loads(raw) if raw else {}
report: dict[str, Any] = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
stale_reasons: list[str] = []

# --- repositories -------------------------------------------------------------------------
status = read_json(KNOWLEDGE / "build_status.json") or {}
repos: list[Path] = []
missing_cwds = []
for entry in status.get("repos") or []:
    cwd = entry.get("cwd")
    if not cwd:
        continue
    p = Path(cwd) if Path(cwd).is_absolute() else (PROJECT / cwd)
    if not p.is_dir():
        missing_cwds.append({"repo": entry.get("repo"), "cwd": cwd})
        continue
    root = git_root(p)
    if root and root not in repos:
        repos.append(root)
for r in ctx.get("repos") or []:
    rp = Path(r).resolve()
    if rp.is_dir() and rp not in repos and (rp / ".git").exists():
        repos.append(rp)
report["build_status"] = {"present": bool(status), "missing_cwds": missing_cwds}
if missing_cwds:
    stale_reasons.append(f"{len(missing_cwds)} build_status cwd(s) no longer exist")

# --- configure age ------------------------------------------------------------------------
configured = read_json(KNOWLEDGE / "configured.json") or {}
cfg_at = configured.get("at")
age = {"configured_at": cfg_at, "repos": []}
if cfg_at:
    try:
        when = datetime.fromisoformat(str(cfg_at).replace("Z", "+00:00"))
        age["age_days"] = (datetime.now(timezone.utc) - when).days
    except ValueError:
        pass
    for repo in repos:
        rc, n = git(repo, "rev-list", "--count", f"--since={cfg_at}", "HEAD")
        rc2, files = git(repo, "log", f"--since={cfg_at}", "--name-only", "--pretty=format:")
        changed = sorted({f for f in files.splitlines() if f})
        manifests = [f for f in changed if Path(f).name in (
            "package.json", "go.mod", "pyproject.toml", "requirements.txt", "Cargo.toml", "pubspec.yaml",
            "pom.xml", "build.gradle", "build.gradle.kts", "Makefile", "Dockerfile", "docker-compose.yml")
            or "/.github/workflows/" in f"/{f}"]
        item = {"repo": str(repo), "commits_since": int(n) if rc == 0 and n.isdigit() else None,
                "files_changed_since": len(changed), "build_files_changed": manifests[:30]}
        age["repos"].append(item)
        if item["commits_since"] and item["commits_since"] >= STALE_COMMITS:
            stale_reasons.append(f"{repo.name}: {item['commits_since']} commits since Configure")
        if manifests:
            stale_reasons.append(f"{repo.name}: build/CI files changed since Configure ({', '.join(manifests[:3])})")
else:
    stale_reasons.append("Configure has not run (knowledge/configured.json missing)")
report["configure"] = age

# --- codebase map -------------------------------------------------------------------------
fresh_gate = Path(__file__).resolve().parent / "explore_freshness.py"
if (KNOWLEDGE / "codebase").is_dir() and fresh_gate.is_file():
    try:
        p = subprocess.run([sys.executable, str(fresh_gate)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120, check=False, env=os.environ.copy())
        line = next((ln for ln in reversed(p.stdout.splitlines()) if ln.strip().startswith("{")), "{}")
        out = json.loads(line)
        report["codebase_map"] = {"reason": out.get("reason"), **(out.get("vars") or {}),
                                  "stale_partitions": (out.get("detail") or {}).get("stale_partitions", [])}
        if (out.get("vars") or {}).get("codebase_stale"):
            stale_reasons.append("codebase map is stale")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        report["codebase_map"] = {"error": str(exc)}
else:
    report["codebase_map"] = {"present": False}

# --- broken references in knowledge/*.md ---------------------------------------------------
REF = re.compile(r"`([A-Za-z0-9_.\-/]+/[A-Za-z0-9_.\-/]*[A-Za-z0-9_\-]|[A-Za-z0-9_\-]+\.[A-Za-z0-9]{1,6})`")
bases = repos + [PROJECT]
broken: list[dict] = []
checked = 0
for md in sorted(KNOWLEDGE.glob("*.md")):
    text = md.read_text(encoding="utf-8", errors="replace")
    for ref in sorted(set(REF.findall(text))):
        if ref.startswith(("http", "knowledge/", "gates/", "runs/")) or "*" in ref or "<" in ref:
            continue
        if "/" not in ref and "." in ref:
            continue  # bare file names (`package.json`) are too ambiguous to judge
        checked += 1
        if not any((b / ref.lstrip("./")).exists() for b in bases):
            broken.append({"doc": md.name, "ref": ref})
report["references"] = {"checked": checked, "broken": broken[:80], "broken_count": len(broken)}
if len(broken) >= 3:
    stale_reasons.append(f"{len(broken)} file references in knowledge/*.md no longer exist")

# --- previous retros ----------------------------------------------------------------------
prior = []
for rec_file in sorted((KNOWLEDGE / "retros").glob("*/recommendations.json")):
    data = read_json(rec_file) or {}
    for r in data.get("recommendations") or []:
        prior.append({"retro": rec_file.parent.name, "id": r.get("id"), "title": r.get("title"), "priority": r.get("priority"),
                      "scope": r.get("scope"), "status": r.get("status", "open")})
report["previous_recommendations"] = prior[-100:]

stale = bool(stale_reasons)
report["knowledge_stale"] = stale
report["stale_reasons"] = stale_reasons

arts = {}
if ctx.get("run_dir"):
    out_dir = Path(ctx["run_dir"]) / "retro"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "docs_health.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    arts = {"docs_health": str(out_dir / "docs_health.json")}
emit(True, ("knowledge looks STALE: " + "; ".join(stale_reasons)) if stale else "knowledge looks current",
     detail={k: report[k] for k in ("stale_reasons", "references")}, artifacts=arts,
     vars={"knowledge_stale": stale})
