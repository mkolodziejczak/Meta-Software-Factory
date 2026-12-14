# /// script
# requires-python = ">=3.12"
# ///
"""Dependency updates, step 2: group what is outdated into update batches, by risk.

Reads ``<run>/outdated.json`` (deps_scan) and the policy: ``knowledge/dependency_updates.json``
(rendered from the module's answers: ignore list, allow_major, max_batches, include_dev), overridden
by the run's options (majors, max_batches, ignore, ecosystems).

Order: security fixes first (per ecosystem and surface; a fix that needs a major goes alone), then
patch and minor updates per ecosystem and surface, then each major alone. Writes
``<run>/batches.json`` ({items, skipped, policy, counts}; the pipeline's foreach walks ``items``)
and ``<run>/deps/plan.md``. Sets ``vars.deps_batches``.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, read_json, verdict  # noqa: E402
from _deps_lib import ECOSYSTEMS, plan_batches, policy, write_json  # noqa: E402

ctx = context()
run_dir = Path(ctx["run_dir"])
src = artifact_path(ctx, "outdated") or run_dir / "outdated.json"
data = read_json(src)
if not isinstance(data, dict):
    verdict(False, f"no scan to plan from: {src} is missing or unreadable (the scan step writes it)")
pol = policy(ctx)
plan = plan_batches(data, pol)
out = run_dir / "batches.json"
write_json(out, plan)

lines = ["# Update plan", "",
         f"Majors {'allowed' if pol['allow_major'] else 'held back'}; at most {pol['max_batches']} batches"
         + (f"; ignoring {', '.join(pol['ignore'])}" if pol["ignore"] else "") + ".", ""]
for b in plan["items"]:
    lines.append(f"## {b['id']}: {b['title']} ({b['risk']} risk)")
    lines.append(f"Surface `{b['surface']}` at `{b['path']}`, {ECOSYSTEMS[b['ecosystem']]['label']} with {b['tool']}.")
    for e in b["packages"]:
        flags = [f for f, on in (("dev", e.get("dev")), ("security: " + ", ".join(e.get("advisories") or []), e.get("security")),
                                 ("transitive", e.get("transitive")), ("needs a major", e.get("needs_major"))) if on]
        lines.append(f"- {e['name']} {e.get('current') or '?'} to {e['target']} ({e['update']})" + (f" [{'; '.join(flags)}]" if flags else ""))
    lines.append("")
if plan["skipped"]:
    lines += ["## Not planned", ""]
    lines += [f"- {s['surface']}: {s['name']} {s.get('current') or '?'} to {s.get('latest') or '?'}: {s['reason']}" for s in plan["skipped"]]
md = run_dir / "deps" / "plan.md"
md.parent.mkdir(parents=True, exist_ok=True)
md.write_text("\n".join(lines) + "\n", encoding="utf-8")

c = plan["counts"]
arts = {"batches": str(out), "plan_md": str(md)}
gate_vars = {"deps_batches": c["batches"], "deps_skipped": c["skipped"]}
if not c["batches"]:
    verdict(True, "nothing to update" + (f"; {c['skipped']} outdated package(s) not planned (see plan)" if c["skipped"] else ": every dependency is current"),
            detail={"skipped": plan["skipped"][:30]}, artifacts=arts, vars=gate_vars)
verdict(True, f"{c['batches']} batch(es), {c['packages']} package(s); {c['skipped']} not planned",
        detail={"batches": [{"id": b["id"], "title": b["title"], "packages": len(b["packages"])} for b in plan["items"]],
                "skipped": plan["skipped"][:30]},
        artifacts=arts, vars=gate_vars)
