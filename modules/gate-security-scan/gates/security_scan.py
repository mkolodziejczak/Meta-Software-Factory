# /// script
# requires-python = ">=3.12"
# ///
"""Security scan: known-vulnerable dependencies, per surface, with whatever audit tool exists.

For every surface (the cwds in the run's ``build_status`` or ``knowledge/build_status.json``,
plus the workspace root) it looks at the manifests in that folder and runs the matching tool
when it is installed:

    package-lock.json / package.json  npm audit --omit=dev --audit-level=high --json
    pnpm-lock.yaml                    pnpm audit --prod --json
    pyproject.toml / requirements*.txt  pip-audit (-r <file> | <dir>) -f json
    go.mod                            govulncheck ./...
    Cargo.lock                        cargo audit --json
    *.csproj / *.sln                  dotnet list package --vulnerable --include-transitive

Policy: the gate fails only on HIGH or CRITICAL findings from a tool that ran. Tools that do not
rate severity report vulnerabilities that matter regardless: govulncheck only reports code that
actually calls the vulnerable function, so its findings count as high; pip-audit and cargo audit
findings count as high when a fixed version exists (an upgrade is available), otherwise they are
reported. A missing tool, a missing lockfile or a tool error is a note, never a failure.

Waivers: ``knowledge/security_waivers.json`` or ``<run_dir>/security_waivers.json``,
``{"waivers": [{"id": "<advisory id, CVE, or package name>", "reason": "..."}]}``. A waiver
without a reason is ignored.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from _common import _absolute_cwds, build_status_path, context, knowledge_path, log, read_json, verdict  # noqa: E402

TIMEOUT_S = 600
HIGH = {"high", "critical"}

ctx = context()
run_dir = Path(ctx["run_dir"])


# ---------------------------------------------------------------------------
# Surfaces and waivers
# ---------------------------------------------------------------------------

def surfaces() -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    p = build_status_path(ctx)
    data = read_json(p) if p is not None else None
    repos = data.get("repos") if isinstance(data, dict) else None
    if isinstance(repos, list):
        for e in _absolute_cwds([r for r in repos if isinstance(r, dict)]):
            if e.get("cwd"):
                out.append((str(e.get("repo") or e["cwd"]), Path(e["cwd"])))
    elif p is not None:
        log(f"build status {p} has no 'repos' list; scanning the workspace only")
    if ctx.get("workspace"):
        out.append(("workspace", Path(ctx["workspace"])))
    seen: set[str] = set()
    uniq = []
    for name, d in out:
        key = str(d.resolve()) if d.exists() else str(d)
        if key not in seen and d.is_dir():
            seen.add(key)
            uniq.append((name, d))
    return uniq


def waivers() -> dict[str, str]:
    out: dict[str, str] = {}
    for p in (knowledge_path("security_waivers.json"), run_dir / "security_waivers.json"):
        data = read_json(p)
        items = data.get("waivers") if isinstance(data, dict) else data
        for w in items or []:
            if isinstance(w, dict) and str(w.get("id") or "").strip() and str(w.get("reason") or "").strip():
                out[str(w["id"]).strip().lower()] = str(w["reason"]).strip()
    return out


WAIVERS = waivers()


def waived(*keys: str) -> bool:
    """A waiver id matches a finding's package, advisory id or alias (or appears in its advisory URL)."""
    for k in keys:
        k = (k or "").lower()
        if k and any(w == k or (len(w) >= 6 and w in k) for w in WAIVERS):
            return True
    return False


# ---------------------------------------------------------------------------
# Running tools
# ---------------------------------------------------------------------------

def run(argv: list[str], cwd: Path) -> tuple[int | None, str, str]:
    exe = shutil.which(argv[0])
    if not exe:
        return None, "", f"{argv[0]} not installed"
    try:
        proc = subprocess.run([exe, *argv[1:]], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return None, "", f"{argv[0]} timed out after {TIMEOUT_S}s"
    except OSError as exc:
        return None, "", f"{argv[0]} could not start: {exc}"
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_json(text: str) -> Any:
    text = text.strip()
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


Finding = dict[str, Any]


def f(tool: str, surface: str, package: str, ident: str, severity: str, title: str = "") -> Finding:
    return {"tool": tool, "surface": surface, "package": package, "id": ident, "severity": severity.lower(), "title": title[:200]}


def scan_npm(name: str, d: Path, notes: list[str]) -> list[Finding] | None:
    code, out, err = run(["npm", "audit", "--omit=dev", "--audit-level=high", "--json"], d)
    if code is None:
        notes.append(f"{name}: npm audit skipped ({err})")
        return None
    data = parse_json(out)
    if not isinstance(data, dict) or "vulnerabilities" not in data:
        notes.append(f"{name}: npm audit gave no report ({(err or out).strip()[:200]})")
        return None
    found = []
    for pkg, v in (data.get("vulnerabilities") or {}).items():
        ids = [str(x.get("url") or x.get("source") or "") for x in v.get("via", []) if isinstance(x, dict)]
        titles = [str(x.get("title") or "") for x in v.get("via", []) if isinstance(x, dict)]
        found.append(f("npm audit", name, pkg, ids[0] if ids else pkg, str(v.get("severity") or "unknown"), titles[0] if titles else ""))
    return found


def scan_pnpm(name: str, d: Path, notes: list[str]) -> list[Finding] | None:
    code, out, err = run(["pnpm", "audit", "--prod", "--json"], d)
    if code is None:
        notes.append(f"{name}: pnpm audit skipped ({err})")
        return None
    data = parse_json(out)
    if not isinstance(data, dict):
        notes.append(f"{name}: pnpm audit gave no report ({(err or out).strip()[:200]})")
        return None
    found = []
    for adv in (data.get("advisories") or {}).values():
        found.append(f("pnpm audit", name, str(adv.get("module_name") or "?"), str(adv.get("github_advisory_id") or adv.get("url") or adv.get("id")),
                       str(adv.get("severity") or "unknown"), str(adv.get("title") or "")))
    return found


def scan_pip(name: str, d: Path, notes: list[str]) -> list[Finding] | None:
    reqs = sorted(d.glob("requirements*.txt"))
    targets: list[list[str]] = [["-r", r.name] for r in reqs] if reqs else [["."]]
    found = []
    for t in targets:
        code, out, err = run(["pip-audit", *t, "-f", "json", "--progress-spinner", "off"], d)
        if code is None:
            notes.append(f"{name}: pip-audit skipped ({err})")
            return None
        data = parse_json(out)
        deps = data.get("dependencies") if isinstance(data, dict) else data
        if not isinstance(deps, list):
            notes.append(f"{name}: pip-audit {' '.join(t)} gave no report ({(err or out).strip()[:200]})")
            continue
        for dep in deps:
            for v in dep.get("vulns") or []:
                sev = "high" if v.get("fix_versions") else "unrated"
                aliases = v.get("aliases") or []
                found.append(f("pip-audit", name, str(dep.get("name")), str(v.get("id")), sev,
                               ("fix: " + ", ".join(v.get("fix_versions") or [])) if v.get("fix_versions") else "no fixed version yet")
                             | {"aliases": aliases})
    return found


def scan_go(name: str, d: Path, notes: list[str]) -> list[Finding] | None:
    code, out, err = run(["govulncheck", "./..."], d)
    if code is None:
        notes.append(f"{name}: govulncheck skipped ({err})")
        return None
    if code == 0:
        return []
    ids = sorted(set(re.findall(r"Vulnerability #\d+: (GO-\d{4}-\d+)", out)))
    if code == 3 or ids:
        return [f("govulncheck", name, "", i, "high", "called by this code") for i in ids] or [f("govulncheck", name, "", "govulncheck", "high", out[-300:])]
    notes.append(f"{name}: govulncheck exited {code} ({(err or out).strip()[-200:]})")
    return None


def scan_cargo(name: str, d: Path, notes: list[str]) -> list[Finding] | None:
    code, out, err = run(["cargo", "audit", "--json"], d)
    if code is None:
        notes.append(f"{name}: cargo audit skipped ({err})")
        return None
    data = parse_json(out)
    if not isinstance(data, dict) or "vulnerabilities" not in data:
        notes.append(f"{name}: cargo audit gave no report (is cargo-audit installed?) ({(err or out).strip()[:200]})")
        return None
    found = []
    for v in (data.get("vulnerabilities") or {}).get("list") or []:
        adv = v.get("advisory") or {}
        patched = (v.get("versions") or {}).get("patched") or []
        found.append(f("cargo audit", name, str((v.get("package") or {}).get("name")), str(adv.get("id")),
                       "high" if patched else "unrated", str(adv.get("title") or "")))
    return found


def scan_dotnet(name: str, d: Path, notes: list[str]) -> list[Finding] | None:
    code, out, err = run(["dotnet", "list", "package", "--vulnerable", "--include-transitive", "--format", "json"], d)
    if code is None:
        notes.append(f"{name}: dotnet skipped ({err})")
        return None
    data = parse_json(out)
    found = []
    if isinstance(data, dict):
        for proj in data.get("projects") or []:
            for fw in proj.get("frameworks") or []:
                for pkg in (fw.get("topLevelPackages") or []) + (fw.get("transitivePackages") or []):
                    for v in pkg.get("vulnerabilities") or []:
                        found.append(f("dotnet", name, str(pkg.get("id")), str(v.get("advisoryurl") or pkg.get("id")), str(v.get("severity") or "unknown")))
        return found
    # Older SDKs: no JSON output; read the table.
    code, out, err = run(["dotnet", "list", "package", "--vulnerable", "--include-transitive"], d)
    if code is None or code != 0:
        notes.append(f"{name}: dotnet list package failed ({(err or out).strip()[-200:]})")
        return None
    for line in out.splitlines():
        m = re.match(r"\s*>\s*(\S+)\s+.*\b(Low|Moderate|High|Critical)\b\s+(\S+)", line)
        if m:
            found.append(f("dotnet", name, m.group(1), m.group(3), m.group(2)))
    return found


def scan(name: str, d: Path, notes: list[str]) -> tuple[list[Finding], list[str]]:
    """Run every tool that matches this folder's manifests; returns findings and the tools that ran."""
    plan: list[tuple[str, Any]] = []
    if (d / "pnpm-lock.yaml").is_file():
        plan.append(("pnpm audit", scan_pnpm))
    elif (d / "package-lock.json").is_file():
        plan.append(("npm audit", scan_npm))
    elif (d / "package.json").is_file():
        notes.append(f"{name}: package.json without a package-lock.json or pnpm-lock.yaml; npm audit needs a lockfile")
    if (d / "pyproject.toml").is_file() or any(d.glob("requirements*.txt")):
        plan.append(("pip-audit", scan_pip))
    if (d / "go.mod").is_file():
        plan.append(("govulncheck", scan_go))
    if (d / "Cargo.lock").is_file():
        plan.append(("cargo audit", scan_cargo))
    elif (d / "Cargo.toml").is_file():
        notes.append(f"{name}: Cargo.toml without Cargo.lock; cargo audit needs a lockfile")
    if any(d.glob("*.csproj")) or any(d.glob("*.sln")) or any(d.glob("*.fsproj")):
        plan.append(("dotnet", scan_dotnet))
    found: list[Finding] = []
    ran: list[str] = []
    for label, fn in plan:
        result = fn(name, d, notes)
        if result is not None:
            ran.append(label)
            found += result
    return found, ran


notes: list[str] = []
findings: list[Finding] = []
scanned: dict[str, list[str]] = {}
for name, d in surfaces():
    fs, ran = scan(name, d, notes)
    findings += fs
    if ran:
        scanned[name] = ran

blocking = [x for x in findings if x["severity"] in HIGH and not waived(x["id"], x["package"], *x.get("aliases", []))]
waived_n = sum(1 for x in findings if x["severity"] in HIGH) - len(blocking)
other = [x for x in findings if x["severity"] not in HIGH]
detail = {"blocking": blocking[:100], "other": other[:100], "scanned": scanned, "notes": notes,
          "waivers": "knowledge/security_waivers.json or <run_dir>/security_waivers.json: {waivers: [{id, reason}]}"}
gate_vars = {"security_high": len(blocking), "security_other": len(other)}
if not scanned:
    if notes:
        verdict(True, f"no audit tool could run, nothing checked: {'; '.join(notes[:4])}", detail=detail, vars=gate_vars)
    verdict(True, "no dependency manifests found on any surface; nothing to scan", detail=detail, vars=gate_vars)
if blocking:
    top = "; ".join(f"{x['surface']}: {x['package'] or '-'} {x['id']} ({x['severity']})" for x in blocking[:8])
    verdict(False, f"{len(blocking)} high/critical dependency vulnerabilit{'y' if len(blocking) == 1 else 'ies'}: {top}. "
            "Upgrade to a fixed version; if a finding truly does not apply, record a waiver with a reason.",
            detail=detail, vars=gate_vars)
tools = ", ".join(k + ": " + "+".join(v) for k, v in scanned.items())
summary = f"no high/critical dependency vulnerabilities ({tools})"
if other:
    summary += f"; {len(other)} lower or unrated finding(s) reported"
if waived_n:
    summary += f"; {waived_n} waived"
if notes:
    summary += f"; {len(notes)} note(s), e.g. {notes[0]}"
verdict(True, summary, detail=detail, vars=gate_vars)
