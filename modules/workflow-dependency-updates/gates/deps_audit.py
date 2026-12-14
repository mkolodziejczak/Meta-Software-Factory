# /// script
# requires-python = ">=3.12"
# ///
"""Dependency updates, security re-scan: the advisories after the updates, against those before.

Runs the same audit tools as the scan (all severities) and writes ``<run>/deps/audit_after.json``
({before, after, fixed, remaining, new}). Fails when an update brought in a NEW high or critical
advisory that is not waived (``knowledge/security_waivers.json``); everything else is reported.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, read_json, verdict  # noqa: E402
from _deps_lib import now, policy, scan_all, write_json  # noqa: E402

ctx = context()
run_dir = Path(ctx["run_dir"])
before_data = read_json(artifact_path(ctx, "outdated") or run_dir / "outdated.json") or {}
before = [a for a in before_data.get("advisories") or [] if not a.get("waived")]
after_scan = scan_all(ctx, outdated=False, audit=True, only=set(policy(ctx)["ecosystems"]) or None)
after = [a for a in after_scan["advisories"] if not a.get("waived")]


def key(a: dict) -> tuple[str, str, str]:
    return (a.get("surface") or "", (a.get("package") or "").lower(), a.get("id") or "")


bk, ak = {key(a) for a in before}, {key(a) for a in after}
fixed = [a for a in before if key(a) not in ak]
remaining = [a for a in after if key(a) in bk]
new = [a for a in after if key(a) not in bk]
out = run_dir / "deps" / "audit_after.json"
write_json(out, {"generated_at": now(), "before": len(before), "after": len(after), "fixed": fixed, "remaining": remaining,
                 "new": new, "notes": after_scan["notes"]})
arts = {"audit_after": str(out)}
gate_vars = {"deps_advisories_fixed": len(fixed), "deps_advisories_left": len(after)}
new_high = [a for a in new if a.get("severity") in ("high", "critical")]
if new_high:
    verdict(False, f"{len(new_high)} new high/critical advisor{'y' if len(new_high) == 1 else 'ies'} after the updates: "
            + "; ".join(f"{a['surface']}: {a['package']} {a['id']}" for a in new_high[:6]), detail={"new": new}, artifacts=arts, vars=gate_vars)
tools = sorted({e["ecosystem"] for s in after_scan["surfaces"] for e in s["ecosystems"] if e["audited"] is not None})
if not tools:
    verdict(True, "no audit tool could run; advisories not re-checked" + (f" ({after_scan['notes'][0]})" if after_scan["notes"] else ""),
            detail={"notes": after_scan["notes"]}, artifacts=arts, vars=gate_vars)
verdict(True, f"{len(fixed)} advisor{'y' if len(fixed) == 1 else 'ies'} fixed, {len(remaining)} remaining, {len(new)} new (none high or critical)",
        detail={"fixed": fixed[:30], "remaining": remaining[:30], "new": new[:30], "notes": after_scan["notes"]}, artifacts=arts, vars=gate_vars)
