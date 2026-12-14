# /// script
# requires-python = ">=3.12"
# ///
"""Dependency updates, step 1: what is outdated, and what has a known advisory, per surface.

Surfaces come from the run's ``build_status`` or ``knowledge/build_status.json`` (Configure); without
them, the workspace and its sub-folders that hold a manifest. Each surface's ecosystems are found
from its manifests and lockfiles, and each is asked with its own tool when installed:

    npm / pnpm / yarn   outdated --json             audit --json
    Python              uv pip list --outdated (or the project's venv pip)   pip-audit
    Go                  go list -m -u -json all     govulncheck
    Rust                cargo outdated --format json   cargo audit --json
    Dart / Flutter      dart|flutter pub outdated --json
    .NET                dotnet list package --outdated   --vulnerable
    PHP                 composer outdated --direct --format=json   composer audit
    Maven / Gradle      versions:display-dependency-updates / dependencyUpdates (best effort)

Writes ``<run>/outdated.json`` ({surfaces, packages, advisories, notes, counts}) and a readable
``<run>/deps/scan.md``. Fails only when there is nothing to scan at all.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402
from _deps_lib import ECOSYSTEMS, counts, now, policy, scan_all, write_json  # noqa: E402

ctx = context()
run_dir = Path(ctx["run_dir"])
pol = policy(ctx)
data = scan_all(ctx, only=set(pol["ecosystems"]) or None)
c = counts(data["packages"], data["advisories"])
result = {"generated_at": now(), "run_id": ctx.get("run_id"), "workspace": ctx.get("workspace"), **data, "counts": c}
out = run_dir / "outdated.json"
write_json(out, result)

lines = ["# Dependency scan", ""]
if not data["surfaces"]:
    lines.append("No dependency manifests were found.")
for s in data["surfaces"]:
    lines.append(f"## {s['surface']}  (`{s['path']}`)")
    for e in s["ecosystems"]:
        state = f"{e['outdated']} outdated" if e["outdated"] is not None else "outdated not checked"
        aud = f", {e['audited']} advisories" if e["audited"] is not None else ""
        lines.append(f"- {ECOSYSTEMS[e['ecosystem']]['label']} ({e['tool']}): {state}{aud}; manifests {', '.join(e['manifests'])}")
    lines.append("")
if data["packages"]:
    lines += ["## Outdated", "", "| Surface | Package | Current | Wanted | Latest | Update | Dev | Advisories |", "|---|---|---|---|---|---|---|---|"]
    for p in sorted(data["packages"], key=lambda p: (p["surface"], p["ecosystem"], p["name"])):
        lines.append(f"| {p['surface']} | {p['name']} | {p['current'] or '?'} | {p['wanted'] or ''} | {p['latest']} | {p['update']} | "
                     f"{'yes' if p['dev'] else ''} | {', '.join(p.get('advisories') or [])} |")
    lines.append("")
if data["advisories"]:
    lines += ["## Advisories", ""]
    for a in data["advisories"]:
        lines.append(f"- {a['surface']}: {a['package']} {a['id']} ({a['severity']}{', waived' if a.get('waived') else ''})"
                     f"{' fixed in ' + a['fixed_in'] if a.get('fixed_in') else ''} {a['title']}")
    lines.append("")
if data["notes"]:
    lines += ["## Notes (what could not be checked)", "", *[f"- {n}" for n in data["notes"]], ""]
md = run_dir / "deps" / "scan.md"
md.parent.mkdir(parents=True, exist_ok=True)
md.write_text("\n".join(lines), encoding="utf-8")

arts = {"outdated": str(out), "scan_md": str(md)}
gate_vars = {"deps_outdated": c["outdated"], "deps_advisories": c["advisories"], "deps_updated": 0, "deps_batches": 0}
if not data["surfaces"]:
    verdict(False, "no dependency manifests found in the workspace (package.json, pyproject.toml, go.mod, Cargo.toml, "
            "pubspec.yaml, *.csproj, composer.json, pom.xml, build.gradle); nothing to update", detail={"notes": data["notes"]},
            artifacts=arts, vars=gate_vars)
checked = sum(1 for s in data["surfaces"] for e in s["ecosystems"] if e["outdated"] is not None)
summary = (f"{c['outdated']} outdated ({c['by_update']['patch']} patch, {c['by_update']['minor']} minor, {c['by_update']['major']} major), "
           f"{c['advisories']} advisories, across {len(data['surfaces'])} surface(s)")
if not checked:
    summary = "no outdated-dependency tool could run; " + summary
if data["notes"]:
    summary += f"; {len(data['notes'])} note(s), e.g. {data['notes'][0]}"
verdict(True, summary, detail={"counts": c, "notes": data["notes"][:20]}, artifacts=arts, vars=gate_vars)
