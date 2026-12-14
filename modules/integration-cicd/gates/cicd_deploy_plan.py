# /// script
# requires-python = ">=3.12"
# ///
"""Deploy plan: what this deployment will ship, where, and how it is checked and undone.

Reads the deploy commands (the module's questions, changeable in the factory's settings), the
workspace's current commit(s), and ``knowledge/deployments.json``: the commits since the last
successful production deployment (or since the last deployment at all) are what will ship.

Writes ``deploy/plan.md`` (for the person approving and for the report) and ``deploy/plan.json``,
and sets ``vars.has_staging`` / ``vars.has_production``. Fails when no deploy command is set at
all, saying where to set one.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import deploy_config, git, load_deployments, now_iso, repos_in  # noqa: E402
from _common import context, verdict  # noqa: E402

STAGES = ("staging", "production")


def last_deployment(items: list[dict], repo: str) -> dict | None:
    """The newest successful deployment that recorded a commit for this repository, production first."""
    for env in ("production", "staging"):
        for d in reversed(items):
            if d.get("environment") == env and d.get("result") == "success" and (d.get("commits") or {}).get(repo):
                return d
    return None


def main() -> None:
    ctx = context()
    cfg = deploy_config()
    has = {s: bool(cfg[f"deploy_{s}_command"]) for s in STAGES}
    if not any(has.values()):
        verdict(False, "no deploy command is set: set deploy_staging_command and/or deploy_production_command "
                "(Factory > Modules > CI/CD, or PUT /api/modules/integration-cicd/settings), then start Deploy again")
    ws = Path(ctx.get("workspace") or ".")
    items = load_deployments()
    repos = []
    for repo in repos_in(ws):
        name = repo.name
        sha = git(["rev-parse", "HEAD"], repo) or ""
        branch = git(["rev-parse", "--abbrev-ref", "HEAD"], repo) or ""
        branch = "" if branch == "HEAD" else branch
        dirty = bool(git(["status", "--porcelain", "--untracked-files=no"], repo))
        prev = last_deployment(items, name)
        since = (prev or {}).get("commits", {}).get(name)
        rng = f"{since}..{sha}" if since and git(["cat-file", "-e", f"{since}^{{commit}}"], repo) is not None else None
        log = git(["log", "--no-merges", "--format=%h %s (%an)", "-n", "50", *( [rng] if rng else [sha] )], repo) or ""
        commits = [ln for ln in log.splitlines() if ln.strip()]
        repos.append({"repo": name, "path": str(repo), "commit": sha, "branch": branch, "dirty": dirty,
                      "since": since, "since_deployment": (prev or {}).get("id"), "since_at": (prev or {}).get("at"),
                      "commits": commits, "first": rng is None})
    plan = {"run_id": ctx.get("run_id"), "at": now_iso(), "stages": {s: {"deploy": cfg[f"deploy_{s}_command"],
            "smoke": cfg[f"smoke_{s}_command"]} for s in STAGES}, "rollback": cfg["rollback_command"], "repos": repos}

    md = ["# Deployment plan", ""]
    for r in repos:
        head = f"## {r['repo']} at {r['commit'][:10]}" + (f" on {r['branch']}" if r["branch"] else "")
        md += [head, ""]
        if r["dirty"]:
            md.append("**Uncommitted changes in the checkout: they are deployed too but recorded under the commit above.**\n")
        if r["first"]:
            md.append("No earlier successful deployment is recorded; the latest commits:" if not r["since"] else
                      f"The last deployed commit {r['since'][:10]} is not in this history; the latest commits:")
        else:
            md.append(f"{len(r['commits'])} commit(s) since the deployment of {r['since'][:10]} ({r['since_at']}):")
        md += [""] + [f"- {c}" for c in (r["commits"][:30] if not r["first"] else r["commits"][:10])] + [""]
        if r["first"] is False and not r["commits"]:
            md.append("Nothing new since that deployment.\n")
    md += ["## Stages", ""]
    for s in STAGES:
        st = plan["stages"][s]
        if not st["deploy"]:
            md.append(f"- **{s.capitalize()}**: skipped (no deploy_{s}_command is set).")
            continue
        smoke = f"`{st['smoke']}`" if st["smoke"] else "none set, so the deployment is not verified"
        md.append(f"- **{s.capitalize()}**: deploy with `{st['deploy']}`; smoke check: {smoke}.")
    md.append(f"- **Rollback** if production's smoke check fails: " + (f"`{cfg['rollback_command']}`." if cfg["rollback_command"] else
              "none set; a failed production deployment must be rolled back by hand."))
    run_dir = Path(ctx["run_dir"])
    (run_dir / "deploy").mkdir(parents=True, exist_ok=True)
    (run_dir / "deploy" / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
    mdp = run_dir / "deploy" / "plan.md"
    mdp.write_text("\n".join(md) + "\n", encoding="utf-8")
    shas = ", ".join(f"{r['repo']} {r['commit'][:10]}" for r in repos) or "the workspace"
    n = sum(len(r["commits"]) for r in repos if not r["first"])
    stages = " then ".join(s for s in STAGES if has[s])
    verdict(True, f"deploying {shas} to {stages}" + (f" ({n} new commit(s))" if n else ""),
            detail=plan, artifacts={"deploy_plan": str(mdp)},
            vars={"has_staging": has["staging"], "has_production": has["production"],
                  "deploy_commit": repos[0]["commit"][:12] if repos else ""})


if __name__ == "__main__":
    main()
