# /// script
# requires-python = ">=3.12"
# ///
"""Review findings: the code review's ``findings.json`` is well-formed and every finding points at
real code.

Reads ``<run_dir>/findings.json`` (or the run's ``findings`` artifact):

    {"target": "...", "verdict": "approve|request_changes|comment", "summary": "...",
     "findings": [{"id": "F1", "severity": "blocker|major|minor|nit", "lens": "correctness",
                   "file": "src/x.py", "line": 12, "title": "...", "explanation": "...",
                   "suggestion": "..."}]}

Checks only what the disk can show:
- the shape: a verdict, a summary, unique ids, known severities and lenses, a title and an
  explanation for every finding, a suggestion for every blocker and major;
- every ``file`` is in the reviewed diff (``<run_dir>/review.diff``) or exists in the workspace;
- every ``line`` is a positive number inside the diff's hunks for that file, or within the file
  in the workspace;
- the verdict agrees with the severities (no ``approve`` with a blocker left).

Whether a finding is right is the lead's judgement; this gate refuses findings that cite nothing
real.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, factory_root, read_json, verdict  # noqa: E402

SEVERITIES = ("blocker", "major", "minor", "nit")
VERDICTS = ("approve", "request_changes", "comment")
LENSES = ("correctness", "tests", "security", "maintainability", "conventions", "performance")
SLACK = 3  # lines around a hunk a finding may point at (the line just above a changed block)


def norm(path: str) -> str:
    p = str(path or "").strip().replace("\\", "/")
    for prefix in ("a/", "b/", "./"):
        if p.startswith(prefix):
            p = p[len(prefix):]
    return p


def parse_diff(text: str) -> dict[str, list[tuple[int, int]]]:
    """{file: [(start, end) line ranges on either side of each hunk]} for every file in a unified diff."""
    files: dict[str, list[tuple[int, int]]] = {}
    cur: str | None = None
    hunk = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
    for line in text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            cur = norm(m.group(2)) if m else None
            if cur:
                files.setdefault(cur, [])
        elif line.startswith("+++ "):
            target = line[4:].strip().split("\t")[0]
            if target != "/dev/null":
                cur = norm(target)
                files.setdefault(cur, [])
        elif line.startswith("--- ") and cur is None:
            source = line[4:].strip().split("\t")[0]
            if source != "/dev/null":
                cur = norm(source)
                files.setdefault(cur, [])
        else:
            m = hunk.match(line)
            if m and cur:
                o_start, o_len = int(m.group(1)), int(m.group(2) or 1)
                n_start, n_len = int(m.group(3)), int(m.group(4) or 1)
                files[cur].append((n_start, n_start + max(n_len, 1) - 1))
                files[cur].append((o_start, o_start + max(o_len, 1) - 1))
    return files


def roots(ctx: dict[str, Any], run_dir: Path) -> list[Path]:
    out: list[Path] = []
    if ctx.get("workspace"):
        out.append(Path(ctx["workspace"]))
    out += [Path(r) for r in ctx.get("repos", []) if isinstance(r, str)]
    data = read_json(run_dir / "branches.json")  # branch per work: the person's own checkout too
    if isinstance(data, dict):
        out += [Path(r["repo"]) for r in data.get("repos", []) if isinstance(r, dict) and r.get("repo")]
        out += [Path(r["worktree"]) for r in data.get("repos", []) if isinstance(r, dict) and r.get("worktree")]
    try:
        from swarm import factory  # the factory engine's own module, when available

        out += [Path(p) for _, p in factory.config().workspace_paths()]
    except Exception:  # noqa: BLE001
        pass
    try:
        out.append(factory_root().parent)
    except Exception:  # noqa: BLE001
        pass
    uniq: list[Path] = []
    for r in out:
        if r not in uniq:
            uniq.append(r)
    return uniq


def find_file(raw: str, bases: list[Path]) -> Path | None:
    p = Path(raw)
    if p.is_absolute():
        return p if p.is_file() else None
    for b in bases:
        if (b / p).is_file():
            return b / p
        # a parent workspace holding several repositories: the diff's path is relative to one of them
        try:
            for child in b.iterdir():
                if child.is_dir() and (child / ".git").exists() and (child / p).is_file():
                    return child / p
        except OSError:
            continue
    return None


def line_count(path: Path) -> int:
    try:
        with path.open("rb") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def check(ctx: dict[str, Any]) -> None:
    run_dir = Path(ctx["run_dir"])
    f = artifact_path(ctx, "findings")
    if not f or not f.is_file():
        f = run_dir / "findings.json"
    data = read_json(f)
    if data is None:
        verdict(False, f"no findings at {f}: write findings.json with target, verdict, summary and findings "
                "(an empty findings list when the review found nothing)")
    if isinstance(data, list):
        verdict(False, f"{f.name} is a bare list: write an object with target, verdict, summary and findings")
    if not isinstance(data, dict):
        verdict(False, f"{f.name} must be a JSON object with target, verdict, summary and findings")

    problems: list[str] = []
    v = str(data.get("verdict") or "").strip().lower().replace(" ", "_").replace("-", "_")
    if v not in VERDICTS:
        problems.append(f"verdict {data.get('verdict')!r} is not one of {', '.join(VERDICTS)}")
    if not str(data.get("summary") or "").strip():
        problems.append("summary is empty: say in a few sentences what the change does and how sound it is")
    findings = data.get("findings")
    if not isinstance(findings, list):
        verdict(False, "findings must be a list (empty when the review found nothing)", detail={"problems": problems})

    diff_file = artifact_path(ctx, "review_diff")
    if not diff_file or not diff_file.is_file():
        diff_file = run_dir / "review.diff"
    diff = parse_diff(diff_file.read_text(encoding="utf-8", errors="replace")) if diff_file.is_file() else {}
    bases = roots(ctx, run_dir)

    seen: set[str] = set()
    counts = {s: 0 for s in SEVERITIES}
    for i, item in enumerate(findings):
        where = f"finding {i + 1}"
        if not isinstance(item, dict):
            problems.append(f"{where} is not an object")
            continue
        fid = str(item.get("id") or "").strip()
        where = f"finding {fid or i + 1}"
        if not fid:
            problems.append(f"{where} has no id")
        elif fid in seen:
            problems.append(f"id {fid} is used twice")
        seen.add(fid)
        sev = str(item.get("severity") or "").strip().lower()
        if sev not in SEVERITIES:
            problems.append(f"{where}: severity {item.get('severity')!r} is not one of {', '.join(SEVERITIES)}")
        else:
            counts[sev] += 1
        lens = str(item.get("lens") or "").strip().lower()
        if not any(lens.startswith(x) for x in LENSES):
            problems.append(f"{where}: lens {item.get('lens')!r} is not one of {', '.join(LENSES)}")
        for key in ("title", "explanation"):
            if not str(item.get(key) or "").strip():
                problems.append(f"{where} has no {key}")
        if sev in ("blocker", "major") and not str(item.get("suggestion") or "").strip():
            problems.append(f"{where} is a {sev} without a suggestion")

        raw = norm(item.get("file") or "")
        if not raw:
            problems.append(f"{where} cites no file")
            continue
        in_diff = raw in diff or next((k for k in diff if k.endswith("/" + raw) or raw.endswith("/" + k)), None)
        key = raw if raw in diff else (in_diff if isinstance(in_diff, str) else None)
        on_disk = find_file(raw, bases)
        if not in_diff and on_disk is None:
            problems.append(f"{where}: {raw} is neither in the reviewed diff nor in the workspace")
            continue
        line = item.get("line")
        if line is None or line == "":
            continue
        try:
            n = int(line)
        except (TypeError, ValueError):
            problems.append(f"{where}: line {line!r} is not a number")
            continue
        if n < 1:
            problems.append(f"{where}: line {n} is not a line")
            continue
        in_hunk = bool(key) and any(a - SLACK <= n <= b + SLACK for a, b in diff.get(key, []))
        in_file = on_disk is not None and n <= line_count(on_disk)
        if not in_hunk and not in_file:
            problems.append(f"{where}: {raw}:{n} is outside the diff's changes and past the end of the file")

    if v == "approve" and counts["blocker"]:
        problems.append(f"the verdict is approve with {counts['blocker']} blocker(s) left: request changes, or prove "
                        "they are not blockers")

    detail = {"findings": len(findings), "by_severity": counts, "verdict": v, "diff_files": len(diff),
              "diff": str(diff_file) if diff_file.is_file() else None, "problems": problems[:40]}
    if problems:
        verdict(False, f"{len(problems)} problem(s) in {f.name}: " + "; ".join(problems[:8])
                + (" …" if len(problems) > 8 else ""), detail=detail, artifacts={"findings": str(f)})
    note = "" if diff_file.is_file() else " (no review.diff saved, so files were checked against the workspace only)"
    verdict(True, f"{len(findings)} finding(s): " + ", ".join(f"{counts[s]} {s}" for s in SEVERITIES) + f"; verdict {v}{note}",
            detail=detail, artifacts={"findings": str(f)}, vars={"review_verdict": v, "review_blockers": counts["blocker"]})


if __name__ == "__main__":
    check(context())
