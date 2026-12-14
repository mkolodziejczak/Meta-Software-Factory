"""CI/CD toolkit (integration-cicd): read CI pipelines of a git repository through its host's CLI.

Shared by this module's gates and its engine routes (the engine loads this file from the
factory's ``gates/`` folder), so the factory's pages, the ``factory ci`` command and the
pipelines read CI the same way. Standard library only.

Platforms:

- **GitHub Actions** through ``gh`` (``gh run list``, ``gh run view --json jobs``,
  ``gh run view --log-failed``);
- **GitLab CI** through ``glab`` (``glab api projects/<path>/pipelines…``, job traces).

The platform is detected per repository from its CI files (``.github/workflows/``,
``.gitlab-ci.yml``), else from the host of its ``origin`` remote. Every function degrades with
a clear message (``CiError``) when the CLI is missing, not signed in, or the repository has no
remote; nothing here writes to the CI host.

Runs are normalised to one shape::

    {id, provider, name, title, branch, sha, status, conclusion, state, url,
     created_at, started_at, updated_at, duration_s, event}

``status``: queued | in_progress | completed; ``conclusion`` (when completed): success |
failure | cancelled | skipped | neutral | timed_out | action_required; ``state`` (what a person
reads): passing | failing | running | cancelled | skipped.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TIMEOUT_S = 45
RED = {"failure", "timed_out", "startup_failure", "action_required"}
GREEN = {"success", "neutral", "skipped"}
PROVIDERS = ("github", "gitlab")
CLI = {"github": "gh", "gitlab": "glab"}
CLI_NAME = {"github": "GitHub CLI (gh)", "gitlab": "GitLab CLI (glab)"}
CLI_URL = {"github": "https://cli.github.com", "gitlab": "https://gitlab.com/gitlab-org/cli"}
PLATFORM = {"github": "GitHub Actions", "gitlab": "GitLab CI"}


class CiError(Exception):
    """Something the person can act on: says what happened and what to do."""


# ---------------------------------------------------------------------------
# Processes
# ---------------------------------------------------------------------------


def run(argv: list[str], cwd: Path | str | None = None, timeout: int = TIMEOUT_S) -> tuple[int, str, str]:
    try:
        p = subprocess.run(argv, cwd=str(cwd) if cwd else None, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", f"{Path(argv[0]).name} did not answer within {timeout}s"
    except OSError as exc:
        return 127, "", f"{Path(argv[0]).name} could not start: {exc}"
    return p.returncode, p.stdout or "", p.stderr or ""


def git(args: list[str], cwd: Path | str, timeout: int = 60) -> str | None:
    code, out, _ = run(["git", *args], cwd, timeout)
    return out.strip() if code == 0 else None


def tool(provider: str) -> str | None:
    return shutil.which(CLI[provider])


def _cli(provider: str, args: list[str], cwd: Path | str, timeout: int = TIMEOUT_S) -> str:
    exe = tool(provider)
    if not exe:
        raise CiError(f"the {CLI_NAME[provider]} is not installed on the machine running the factory; "
                      f"install it from {CLI_URL[provider]} and sign in (`{CLI[provider]} auth login`)")
    code, out, err = run([exe, *args], cwd, timeout)
    if code != 0:
        msg = (err or out or f"{CLI[provider]} exited {code}").strip()
        low = msg.lower()
        if "auth login" in low or "not logged" in low or "authentication" in low or "401" in low:
            raise CiError(f"the {CLI_NAME[provider]} is not signed in: run `{CLI[provider]} auth login` "
                          f"on the machine running the factory ({msg[-200:]})")
        raise CiError(msg[-600:])
    return out


def _json(provider: str, args: list[str], cwd: Path | str, timeout: int = TIMEOUT_S) -> Any:
    out = _cli(provider, args, cwd, timeout)
    try:
        return json.loads(out or "null")
    except json.JSONDecodeError as exc:
        raise CiError(f"{CLI[provider]} returned something that is not JSON: {out[:200]!r}") from exc


# ---------------------------------------------------------------------------
# Repositories
# ---------------------------------------------------------------------------

_HOST = re.compile(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)[:/]+(.+?)(?:\.git)?/?$", re.I)


def remote_url(repo: Path | str) -> str | None:
    return git(["remote", "get-url", "origin"], repo)


def remote_parts(url: str | None) -> tuple[str | None, str | None]:
    """(host, owner/name path) of a remote URL, https or ssh."""
    m = _HOST.match((url or "").strip())
    if not m:
        return None, None
    return m.group(1).lower(), m.group(2).strip("/")


def detect(repo: Path | str) -> tuple[str | None, str]:
    """(provider, why) — from the repository's CI files first, else from its remote's host."""
    r = Path(repo)
    wf = r / ".github" / "workflows"
    if wf.is_dir() and any(p.suffix in (".yml", ".yaml") for p in wf.iterdir()):
        return "github", "GitHub Actions workflows in .github/workflows"
    if (r / ".gitlab-ci.yml").is_file():
        return "gitlab", ".gitlab-ci.yml in the repository"
    host, _ = remote_parts(remote_url(r))
    if host and "github" in host:
        return "github", f"origin is on {host} (no workflow files yet)"
    if host and "gitlab" in host:
        return "gitlab", f"origin is on {host} (no .gitlab-ci.yml yet)"
    if host:
        return None, f"origin is on {host}, which is neither GitHub nor GitLab"
    return None, "no CI configuration and no origin remote"


def ci_files(repo: Path | str) -> list[str]:
    r = Path(repo)
    out = []
    wf = r / ".github" / "workflows"
    if wf.is_dir():
        out += sorted(f".github/workflows/{p.name}" for p in wf.iterdir() if p.suffix in (".yml", ".yaml"))
    if (r / ".gitlab-ci.yml").is_file():
        out.append(".gitlab-ci.yml")
    return out


def current_branch(repo: Path | str) -> str | None:
    b = git(["rev-parse", "--abbrev-ref", "HEAD"], repo)
    return None if b in (None, "HEAD") else b


def head(repo: Path | str) -> str | None:
    return git(["rev-parse", "HEAD"], repo)


def default_branch(repo: Path | str, provider: str | None = None) -> str | None:
    ref = git(["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], repo)
    if ref:
        return ref.removeprefix("refs/remotes/origin/")
    if provider == "github" and tool("github"):
        try:
            info = _json("github", ["repo", "view", "--json", "defaultBranchRef"], repo) or {}
            name = (info.get("defaultBranchRef") or {}).get("name")
            if name:
                return name
        except CiError:
            pass
    if provider == "gitlab" and tool("gitlab"):
        try:
            info = _json("gitlab", ["api", f"projects/{_gl_project(repo)}"], repo) or {}
            if info.get("default_branch"):
                return info["default_branch"]
        except CiError:
            pass
    for name in ("main", "master"):
        if git(["rev-parse", "--verify", "--quiet", f"refs/heads/{name}"], repo) is not None:
            return name
    return None


def pushed(repo: Path | str, branch: str) -> bool:
    """The branch exists on origin as far as this clone knows (a push or fetch recorded it)."""
    return git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"], repo) is not None


def _gl_project(repo: Path | str) -> str:
    _, path = remote_parts(remote_url(repo))
    if not path:
        raise CiError("this repository has no origin remote on GitLab")
    return urllib.parse.quote(path, safe="")


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------


def _ts(s: str | None) -> float | None:
    if not s or s.startswith("0001-"):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _duration(start: str | None, end: str | None, running: bool) -> int | None:
    a = _ts(start)
    b = time.time() if running else _ts(end)
    if a is None or b is None or b < a:
        return None
    return int(b - a)


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------


def state_of(status: str | None, conclusion: str | None) -> str:
    if status != "completed":
        return "running"
    if conclusion in RED:
        return "failing"
    if conclusion == "cancelled":
        return "cancelled"
    if conclusion == "skipped":
        return "skipped"
    return "passing"


def _gh_run(r: dict[str, Any]) -> dict[str, Any]:
    status = r.get("status") or ""
    status = "completed" if status == "completed" else ("queued" if status in ("queued", "requested", "waiting", "pending") else "in_progress")
    conclusion = (r.get("conclusion") or None) if status == "completed" else None
    if conclusion == "stale":
        conclusion = "cancelled"
    if conclusion == "startup_failure":
        conclusion = "failure"
    start = r.get("startedAt") or r.get("createdAt")
    return {
        "id": str(r.get("databaseId") or r.get("number") or ""), "provider": "github",
        "name": r.get("workflowName") or r.get("name") or "workflow", "title": r.get("displayTitle") or "",
        "branch": r.get("headBranch"), "sha": r.get("headSha"), "status": status, "conclusion": conclusion,
        "state": state_of(status, conclusion), "url": r.get("url"), "created_at": r.get("createdAt"),
        "started_at": start, "updated_at": r.get("updatedAt"), "event": r.get("event"),
        "duration_s": _duration(start, r.get("updatedAt"), status != "completed"),
    }


_GL_STATUS = {
    "created": ("queued", None), "waiting_for_resource": ("queued", None), "preparing": ("queued", None),
    "pending": ("queued", None), "scheduled": ("queued", None), "running": ("in_progress", None),
    "success": ("completed", "success"), "failed": ("completed", "failure"), "canceled": ("completed", "cancelled"),
    "canceling": ("in_progress", None), "skipped": ("completed", "skipped"), "manual": ("completed", "neutral"),
}


def _gl_run(p: dict[str, Any]) -> dict[str, Any]:
    status, conclusion = _GL_STATUS.get(p.get("status") or "", ("in_progress", None))
    start = p.get("started_at") or p.get("created_at")
    end = p.get("finished_at") or p.get("updated_at")
    dur = p.get("duration")
    return {
        "id": str(p.get("id") or ""), "provider": "gitlab", "name": p.get("name") or f"pipeline #{p.get('iid') or p.get('id')}",
        "title": p.get("name") or "", "branch": p.get("ref"), "sha": p.get("sha"), "status": status, "conclusion": conclusion,
        "state": state_of(status, conclusion), "url": p.get("web_url"), "created_at": p.get("created_at"),
        "started_at": start, "updated_at": end, "event": p.get("source"),
        "duration_s": int(dur) if isinstance(dur, (int, float)) else _duration(start, end, status != "completed"),
    }


GH_FIELDS = "databaseId,number,status,conclusion,headSha,headBranch,workflowName,displayTitle,url,createdAt,startedAt,updatedAt,event"
GH_FIELDS_MIN = "databaseId,status,conclusion,headSha,headBranch,workflowName,displayTitle,url,createdAt,updatedAt,event"


def list_runs(provider: str, repo: Path | str, branch: str | None, limit: int = 10) -> list[dict[str, Any]]:
    """Latest pipelines / workflow runs, newest first (all branches when ``branch`` is None)."""
    if provider == "github":
        base = ["run", "list", "--limit", str(limit)] + (["--branch", branch] if branch else [])
        try:
            data = _json("github", [*base, "--json", GH_FIELDS], repo)
        except CiError as exc:
            if "field" not in str(exc).lower():
                raise
            data = _json("github", [*base, "--json", GH_FIELDS_MIN], repo)  # an older gh
        return [_gh_run(r) for r in (data or [])][:limit]
    if provider == "gitlab":
        path = f"projects/{_gl_project(repo)}/pipelines" + (f"?ref={urllib.parse.quote(branch, safe='')}" if branch else "")
        data = _json("gitlab", ["api", path], repo)
        return [_gl_run(p) for p in (data or [])][:limit]
    raise CiError("no CI platform detected for this repository")


def jobs(provider: str, repo: Path | str, run_id: str) -> list[dict[str, Any]]:
    """Jobs of one run: {id, name, status, conclusion, state, url, failed_steps, duration_s}."""
    out = []
    if provider == "github":
        data = _json("github", ["run", "view", str(run_id), "--json", "jobs"], repo) or {}
        for j in data.get("jobs") or []:
            status = "completed" if j.get("status") == "completed" else ("queued" if j.get("status") in ("queued", "waiting", "pending") else "in_progress")
            conclusion = (j.get("conclusion") or None) if status == "completed" else None
            out.append({"id": str(j.get("databaseId") or ""), "name": j.get("name") or "job", "status": status,
                        "conclusion": conclusion, "state": state_of(status, conclusion), "url": j.get("url"),
                        "failed_steps": [s.get("name") for s in j.get("steps") or [] if (s.get("conclusion") or "") in RED],
                        "duration_s": _duration(j.get("startedAt"), j.get("completedAt"), status != "completed")})
        return out
    if provider == "gitlab":
        data = _json("gitlab", ["api", f"projects/{_gl_project(repo)}/pipelines/{run_id}/jobs"], repo) or []
        for j in data:
            status, conclusion = _GL_STATUS.get(j.get("status") or "", ("in_progress", None))
            if conclusion == "failure" and j.get("allow_failure"):
                conclusion = "neutral"
            out.append({"id": str(j.get("id") or ""), "name": j.get("name") or "job", "stage": j.get("stage"), "status": status,
                        "conclusion": conclusion, "state": state_of(status, conclusion), "url": j.get("web_url"),
                        "failed_steps": [j["stage"]] if conclusion == "failure" and j.get("stage") else [],
                        "duration_s": int(j["duration"]) if isinstance(j.get("duration"), (int, float)) else None})
        return out
    raise CiError("no CI platform detected for this repository")


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


def failed_log(provider: str, repo: Path | str, run_id: str, max_chars: int = 400_000) -> str:
    """The logs of the failed jobs of one run (plain text, ANSI colours removed)."""
    if provider == "github":
        text = _gh_log(_cli("github", ["run", "view", str(run_id), "--log-failed"], repo, timeout=120))
    elif provider == "gitlab":
        parts = []
        for j in jobs("gitlab", repo, run_id):
            if j["conclusion"] in RED:
                trace = _cli("gitlab", ["api", f"projects/{_gl_project(repo)}/jobs/{j['id']}/trace"], repo, timeout=120)
                parts.append(f"===== job {j['name']} ({j.get('stage') or 'job'}) =====\n{trace}")
        text = "\n".join(parts)
    else:
        raise CiError("no CI platform detected for this repository")
    text = _ANSI.sub("", text).replace("\r\n", "\n")
    return text[-max_chars:]


_GH_LINE = re.compile(r"^([^\t]*)\t([^\t]*)\t(?:\ufeff)?(\d{4}-\d\d-\d\dT[\d:.]+Z ?)?(.*)$")


def _gh_log(raw: str) -> str:
    """`gh run view --log-failed` prefixes every line with job, step and timestamp: keep the text,
    with one header line each time the job or step changes."""
    out: list[str] = []
    where = None
    for line in raw.replace("\r\n", "\n").split("\n"):
        m = _GH_LINE.match(line)
        if not m:
            out.append(line)
            continue
        job, step, _, text = m.groups()
        if (job, step) != where:
            where = (job, step)
            out.append(f"===== {job}: {step} =====")
        out.append(text)
    return "\n".join(out)


_ERRORISH = re.compile(r"\b(error|errors|failed|failure|fail|exception|traceback|panic|assert|fatal|✕|✘)\b", re.I)


def excerpt(text: str, tail: int = 30, hits: int = 30) -> str:
    """What a person reads first: the lines that look like errors (from the whole log), then the end."""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    if not lines:
        return ""
    if len(lines) <= tail:
        return "\n".join(lines)
    end = lines[-tail:]
    errors = [ln for ln in lines if _ERRORISH.search(ln) and not ln.startswith("===== ")][-hits:]
    head = [ln for ln in lines if ln.startswith("===== ")][:1]
    if not errors:
        return "\n".join(head + ["…"] + end)
    return "\n".join(head + errors + ["", f"… the last {len(end)} lines:"] + end)


def run_id_from(text: str) -> str:
    """A run id from a run URL (GitHub .../actions/runs/<id>, GitLab .../-/pipelines/<id>) or the id itself."""
    t = (text or "").strip()
    m = re.search(r"/actions/runs/(\d+)", t) or re.search(r"/pipelines/(\d+)", t) or re.fullmatch(r"#?(\d+)", t)
    if not m:
        raise CiError(f"not a CI run id or URL: {text!r}")
    return m.group(1)


# ---------------------------------------------------------------------------
# Factory layout (for gates and the engine alike)
# ---------------------------------------------------------------------------


def factory_root() -> Path:
    env = os.environ.get("FACTORY_ROOT")
    return Path(env).resolve() if env else Path(__file__).resolve().parent.parent


def runs_dir() -> Path:
    env = os.environ.get("SWARM_RUNS")
    return Path(env).resolve() if env else factory_root() / "runs"


def workspace_repos(fallback: str | Path | None = None) -> list[dict[str, Any]]:
    """[{id, path}] for the factory's workspaces (factory.yaml), else the given folder and git repos in it."""
    out: list[dict[str, Any]] = []
    cfg = factory_root() / "factory.yaml"
    if cfg.is_file():
        try:
            import yaml  # noqa: PLC0415 — the engine's interpreter has it

            data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
            for w in data.get("workspaces") or []:
                if isinstance(w, dict) and w.get("path"):
                    out.append({"id": str(w.get("id") or w["path"]), "path": (factory_root().parent / w["path"]).resolve()})
        except Exception:  # noqa: BLE001 — stdlib-only interpreter: fall back below
            out = []
    if not out and fallback:
        ws = Path(fallback)
        if (ws / ".git").exists():
            out = [{"id": ws.name, "path": ws.resolve()}]
        elif ws.is_dir():
            out = [{"id": p.name, "path": p.resolve()} for p in sorted(ws.iterdir()) if p.is_dir() and (p / ".git").exists()]
    return out


def deployments_path() -> Path:
    return factory_root() / "knowledge" / "deployments.json"


def load_deployments() -> list[dict[str, Any]]:
    p = deployments_path()
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("deployments") if isinstance(data, dict) else data
    return [d for d in items or [] if isinstance(d, dict)]


def save_deployments(items: list[dict[str, Any]]) -> None:
    p = deployments_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"deployments": items[-500:]}, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def upsert_deployment(record: dict[str, Any]) -> dict[str, Any]:
    items = load_deployments()
    for i, d in enumerate(items):
        if d.get("id") == record["id"]:
            items[i] = {**d, **record}
            save_deployments(items)
            return items[i]
    items.append(record)
    save_deployments(items)
    return record


DEPLOY_KEYS = ("deploy_staging_command", "smoke_staging_command", "deploy_production_command",
               "smoke_production_command", "rollback_command")


def deploy_config() -> dict[str, str]:
    """The deploy commands: the profile's answers (gates/cicd_deploy.json), overridden by the module's settings."""
    out = {k: "" for k in DEPLOY_KEYS}
    base = factory_root() / "gates" / "cicd_deploy.json"
    for src in (base, factory_root() / "runs" / "module_settings.json"):
        try:
            data = json.loads(src.read_text(encoding="utf-8")) if src.is_file() else {}
        except (OSError, ValueError):
            data = {}
        if src.name == "module_settings.json":
            data = data.get("integration-cicd") or {}
        for k in DEPLOY_KEYS:
            if isinstance(data.get(k), str):
                out[k] = data[k].strip()
    return out


def shell_argv(command: str) -> list[str]:
    """A command line as people type it, run by a shell: sh on POSIX; on Windows Git Bash when
    installed (never WSL's bash), else cmd."""
    if os.name != "nt":
        return ["/bin/sh", "-c", command]
    for candidate in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
        if Path(candidate).is_file():
            return [candidate, "-c", command]
    return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", command]


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# For the pipelines: failures of a commit, waiting for CI
# ---------------------------------------------------------------------------


def runs_for_commit(provider: str, repo: Path | str, branch: str, sha: str | None, limit: int = 20) -> list[dict[str, Any]]:
    """The runs on ``branch`` for commit ``sha`` (the newest commit that has runs when sha is None)."""
    runs = list_runs(provider, repo, branch, limit)
    if not runs:
        return []
    sha = sha or runs[0].get("sha")
    return [r for r in runs if r.get("sha") == sha]


def overall(runs: list[dict[str, Any]]) -> str:
    """none | running | failing | cancelled | passing — for a set of runs on one commit."""
    if not runs:
        return "none"
    states = {r["state"] for r in runs}
    if "running" in states:
        return "running"
    if "failing" in states:
        return "failing"
    if "cancelled" in states:
        return "cancelled"
    return "passing"


def collect_failures(provider: str, repo: Path | str, runs: list[dict[str, Any]], out_dir: Path, label: str) -> list[dict[str, Any]]:
    """Failing jobs of the given runs with their logs saved under ``out_dir`` and an excerpt each."""
    out_dir.mkdir(parents=True, exist_ok=True)
    found = []
    for r in runs:
        if r["state"] not in ("failing", "cancelled"):
            continue
        try:
            js = [j for j in jobs(provider, repo, r["id"]) if j["state"] in ("failing", "cancelled")]
        except CiError as exc:
            js, err = [], str(exc)
        else:
            err = ""
        try:
            text = failed_log(provider, repo, r["id"])
        except CiError as exc:
            text, err = "", (err + "; " if err else "") + f"log: {exc}"
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"{label}-{r['id']}")
        log_path = out_dir / f"{safe}.log"
        log_path.write_text(text or f"(no log could be read: {err})", encoding="utf-8")
        found.append({"run": r, "jobs": js, "log": str(log_path), "excerpt": excerpt(text), "error": err})
    return found


def failures_markdown(sections: list[dict[str, Any]]) -> str:
    """The failures document the fixer reads: per repository, per failing run, its jobs and log excerpt."""
    lines = ["# CI failures", ""]
    if not any(s["failures"] for s in sections):
        lines.append("No failing CI run.")
    for s in sections:
        for f in s["failures"]:
            r = f["run"]
            lines += [f"## {s['id']}: {r['name']} on {s['branch']} ({r['conclusion'] or r['state']})", "",
                      f"- Run: {r['url'] or r['id']} (commit {str(r.get('sha') or '')[:10]})",
                      f"- Folder to fix it in: `{s['path']}`",
                      f"- Full log of the failed jobs: `{f['log']}`"]
            for j in f["jobs"]:
                steps = f" (steps: {', '.join(x for x in j['failed_steps'] if x)})" if j.get("failed_steps") else ""
                lines.append(f"- Failed job: **{j['name']}**{steps}" + (f" {j['url']}" if j.get("url") else ""))
            if f["error"]:
                lines.append(f"- Could not read everything: {f['error']}")
            lines += ["", "```text", f["excerpt"] or "(empty log)", "```", ""]
    return "\n".join(lines) + "\n"


def wait_for_commit(provider: str, repo: Path | str, branch: str, sha: str, *, timeout_s: float, poll_s: float,
                    appear_s: float) -> tuple[str, list[dict[str, Any]], str]:
    """Poll until every CI run for ``sha`` has finished: (outcome, runs, why).

    outcome: passing | failing | cancelled | timeout | none (no run started within ``appear_s``).
    A finished set is confirmed by one more poll, so a workflow that starts after another is seen.
    """
    start = time.monotonic()
    confirmed: list[str] | None = None
    last: list[dict[str, Any]] = []
    errors = 0
    while True:
        try:
            last = runs_for_commit(provider, repo, branch, sha)
            errors = 0
        except CiError as exc:
            errors += 1
            if errors >= 5:
                return "error", last, str(exc)
        state = overall(last)
        elapsed = time.monotonic() - start
        if state in ("passing", "failing", "cancelled"):
            ids = sorted(f"{r['id']}:{r['state']}" for r in last)
            if confirmed == ids:
                return state, last, ""
            confirmed = ids
        else:
            confirmed = None
        if state == "none" and elapsed >= appear_s:
            return "none", [], f"no CI run started for commit {sha[:10]} on {branch} within {int(appear_s)}s"
        if elapsed >= timeout_s:
            return "timeout", last, f"CI did not finish within {int(timeout_s)}s"
        time.sleep(max(0.05, min(poll_s, timeout_s - elapsed)))


def approval(run_dir: str | Path, phase_id: str) -> dict[str, Any] | None:
    """The latest answered approval asked in ``phase_id`` of this run (questions/<id>.json), else None."""
    qdir = Path(run_dir) / "questions"
    best: dict[str, Any] | None = None
    if not qdir.is_dir():
        return None
    for f in qdir.glob("*.json"):
        try:
            q = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(q, dict) or q.get("phase_id") != phase_id or q.get("kind") != "approval" or q.get("status") != "answered":
            continue
        if best is None or str(q.get("answered_at") or "") > str(best.get("answered_at") or ""):
            best = q
    return best


# ---------------------------------------------------------------------------
# For the deploy pipeline
# ---------------------------------------------------------------------------


def repos_in(workspace: str | Path) -> list[Path]:
    """The git repository the workspace is, or the git repositories directly inside it."""
    ws = Path(workspace)
    if (ws / ".git").exists():
        return [ws]
    return [p for p in sorted(ws.iterdir()) if p.is_dir() and (p / ".git").exists()] if ws.is_dir() else []


def run_shell(command: str, cwd: str | Path, env: dict[str, str] | None = None, timeout: int = 1800) -> tuple[int | None, str, int]:
    """(exit code or None when it could not finish, combined output, seconds)."""
    start = time.monotonic()
    try:
        p = subprocess.run(shell_argv(command), cwd=str(cwd), env={**os.environ, **(env or {})}, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        return None, out + f"\n(stopped: did not finish within {timeout}s)", int(time.monotonic() - start)
    except OSError as exc:
        return None, f"could not start: {exc}", int(time.monotonic() - start)
    out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
    return p.returncode, _ANSI.sub("", out).strip(), int(time.monotonic() - start)


def http_check(url: str, attempts: int = 3, wait_s: float = 5.0, timeout: int = 30) -> tuple[bool, str]:
    """GET a URL until it answers below 400 (a few attempts: a fresh deployment may still be starting)."""
    import urllib.error  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    last = ""
    for i in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "software-factory-smoke"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — the person's own URL
                code = resp.status
                body = resp.read(2000).decode("utf-8", "replace")
            if code < 400:
                return True, f"GET {url} -> {code}\n{body[:500]}"
            last = f"GET {url} -> {code}"
        except urllib.error.HTTPError as exc:
            last = f"GET {url} -> {exc.code} {exc.reason}"
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last = f"GET {url} failed: {getattr(exc, 'reason', exc)}"
        if i + 1 < attempts:
            time.sleep(wait_s)
    return False, last
