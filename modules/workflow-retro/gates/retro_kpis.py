# /// script
# requires-python = ">=3.12"
# ///
"""Retro, step 1: deterministic KPIs over the factory's past runs.

Reads ``<factory>/runs/<run_id>/``: ``run_state.json`` (status, timings, cost, phase ledger,
error), ``events.jsonl`` (every gate verdict, agent failure/retry, rate-limit wait, question),
``gates/<phase>/outcome.json`` (fallback when there are no events) and ``questions/*.json``
(what the people were asked, and how long answers took). Skips retro runs and the current run.

Writes ``retro/kpis.json`` (everything, per run and aggregated) and ``retro/kpis.md`` into the run
folder. Never fails on data: a factory without runs passes with ``vars.retro_run_count == 0``.

By hand: ``python gates/retro_kpis.py`` from the factory folder prints the summary (no engine
context needed; writes nothing).
"""

from __future__ import annotations

import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError, ValueError):
        pass

FACTORY = Path(__file__).resolve().parent.parent
RUNS = FACTORY / "runs"
FINISHED = {"completed", "failed", "cancelled"}


def emit(passed: bool, reason: str, detail: dict | None = None, artifacts: dict | None = None, vars: dict | None = None) -> None:  # noqa: A002
    print(json.dumps({"passed": passed, "reason": reason, "detail": detail or {}, "artifacts": artifacts or {},
                      "vars": vars or {}}, default=str), flush=True)
    sys.exit(0)


def parse_ts(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def read_json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return None


def events(run_dir: Path):
    p = run_dir / "events.jsonl"
    if not p.is_file():
        return
    with p.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue


_BASE = re.compile(r"(\[[^\]]*\])?(#\d+)?$")


def base_phase(name: str) -> str:
    return _BASE.sub("", name)


def norm_error(text: str) -> str:
    t = re.sub(r"[0-9a-f]{8,}", "<id>", str(text).lower())
    t = re.sub(r"\d+", "<n>", t)
    return " ".join(t.split())[:160]


def kind_of(st: dict) -> str:
    if st.get("team_id") or st.get("process_id"):
        return f"{st.get('team_id') or '-'}/{st.get('process_id') or '-'}"
    return st.get("harness_id") or "?"


def gate_name(phase_id: str, scripts: dict[str, str]) -> str:
    s = scripts.get(phase_id)
    return Path(s).name if s else base_phase(phase_id)


def one_run(run_dir: Path, st: dict) -> dict:
    created, started, finished = parse_ts(st.get("created_at")), parse_ts(st.get("started_at")), parse_ts(st.get("finished_at"))
    phases = st.get("phases") or {}
    retries = {k: rec.get("attempts", 0) - 1 for k, rec in phases.items() if (rec.get("attempts") or 0) > 1}
    failed_phases = sorted({base_phase(k) for k, rec in phases.items() if rec.get("status") == "failed"})
    gate_scripts: dict[str, str] = {}
    gate_fail: list[dict] = []
    gate_pass = Counter()
    ev_counts = Counter()
    agent_fail: list[str] = []
    saw_events = False
    for e in events(run_dir):
        saw_events = True
        k = e.get("kind")
        ev_counts[k] += 1
        data = e.get("data") or {}
        pid = e.get("phase_id") or ""
        if k == "gate.started":
            script = next((a for a in reversed(data.get("argv") or []) if str(a).endswith(".py")), None)
            if script:
                gate_scripts[pid] = script
        elif k == "gate.verdict":
            if data.get("passed"):
                gate_pass[gate_name(pid, gate_scripts)] += 1
            else:
                gate_fail.append({"gate": gate_name(pid, gate_scripts), "phase": pid, "item": e.get("item"),
                                  "round": e.get("round"), "reason": str(data.get("reason") or e.get("message") or "")[:400],
                                  "on_fail": data.get("on_fail")})
        elif k == "agent.failed":
            agent_fail.append(str(e.get("message") or "")[:300])
    if not saw_events:
        for oc in sorted((run_dir / "gates").glob("*/outcome.json")):
            o = read_json(oc) or {}
            name = base_phase(oc.parent.name)
            if o.get("passed"):
                gate_pass[name] += 1
            else:
                gate_fail.append({"gate": name, "phase": oc.parent.name, "reason": str(o.get("reason") or "")[:400]})
    questions = []
    for q in sorted((run_dir / "questions").glob("*.json")):
        d = read_json(q)
        if not isinstance(d, dict) or "text" not in d:
            continue
        asked, answered = parse_ts(d.get("asked_at")), parse_ts(d.get("answered_at"))
        questions.append({"id": d.get("id"), "kind": d.get("kind"), "status": d.get("status"), "phase": d.get("phase_id"),
                          "asked_by": d.get("asked_by"), "text": " ".join(str(d.get("text")).split())[:240],
                          "decision": d.get("decision") or None,
                          "wait_s": int((answered - asked).total_seconds()) if asked and answered else None})
    return {
        "run_id": st.get("run_id") or run_dir.name,
        "kind": kind_of(st),
        "harness_id": st.get("harness_id"),
        "title": (st.get("title") or "")[:160],
        "status": st.get("status"),
        "created_at": st.get("created_at"),
        "duration_s": int((finished - started).total_seconds()) if started and finished else None,
        "cost_usd": round(float(st.get("total_cost_usd") or 0), 4),
        "premium_requests": st.get("total_premium_requests") or 0,
        "tokens_in": st.get("total_input_tokens") or 0,
        "tokens_out": st.get("total_output_tokens") or 0,
        "agent_invocations": st.get("agent_invocations") or 0,
        "error": (st.get("error") or "")[:400] or None,
        "failed_phases": failed_phases,
        "retries": sum(retries.values()),
        "retried_phases": {base_phase(k): v for k, v in retries.items()},
        "gate_failures": gate_fail,
        "gate_passes": dict(gate_pass),
        "agent_failures": agent_fail[:10],
        "agent_retries": ev_counts.get("agent.retry", 0),
        "rate_limit_waits": max(ev_counts.get("ratelimit.wait", 0), st.get("rate_limit_events") or 0),
        "questions": questions,
        "paused_on": st.get("paused_on"),
        "_created": created,
    }


def main() -> None:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    ctx = json.loads(raw) if raw else {}
    inputs = ctx.get("inputs") or {}
    try:
        raw_days = inputs.get("since_days")
        since_days = 30 if raw_days in (None, "") else int(raw_days)
    except (TypeError, ValueError):
        since_days = 30
    me = ctx.get("run_id")
    my_harness = ctx.get("harness_id") or "retro"
    cutoff = datetime.now(timezone.utc) - timedelta(days=since_days) if since_days > 0 else None
    now = datetime.now(timezone.utc)

    runs: list[dict] = []
    skipped = Counter()
    if RUNS.is_dir():
        for d in sorted(p for p in RUNS.iterdir() if p.is_dir()):
            st = read_json(d / "run_state.json")
            if not isinstance(st, dict):
                continue
            if st.get("run_id") == me or d.name == me:
                skipped["current"] += 1
                continue
            if st.get("harness_id") == my_harness:
                skipped["retro"] += 1
                continue
            r = one_run(d, st)
            if cutoff and r["_created"] and r["_created"] < cutoff:
                skipped["older"] += 1
                continue
            runs.append(r)
    runs.sort(key=lambda r: r["_created"] or now)

    by_status = Counter(r["status"] for r in runs)
    by_kind: dict[str, Counter] = defaultdict(Counter)
    for r in runs:
        by_kind[r["kind"]][r["status"]] += 1
    finished = [r for r in runs if r["status"] in FINISHED]
    completed = [r for r in runs if r["status"] == "completed"]
    durations = [r["duration_s"] for r in finished if r["duration_s"] is not None]
    abandoned = [r["run_id"] for r in runs if r["status"] not in FINISHED and r["_created"] and now - r["_created"] > timedelta(hours=24)]

    gate_fail_by: dict[str, dict] = {}
    for r in runs:
        for g in r["gate_failures"]:
            e = gate_fail_by.setdefault(g["gate"], {"gate": g["gate"], "failures": 0, "runs": set(), "reasons": Counter()})
            e["failures"] += 1
            e["runs"].add(r["run_id"])
            e["reasons"][g["reason"][:200]] += 1
    gate_passes = Counter()
    for r in runs:
        gate_passes.update(r["gate_passes"])
    gates = sorted(
        ({"gate": e["gate"], "failures": e["failures"], "passes": gate_passes.get(e["gate"], 0), "runs_affected": len(e["runs"]),
          "runs": sorted(e["runs"])[:20], "top_reasons": [{"reason": k, "count": v} for k, v in e["reasons"].most_common(3)]}
         for e in gate_fail_by.values()),
        key=lambda x: -x["failures"])

    phase_fail = Counter(p for r in runs for p in r["failed_phases"])
    phase_retry = Counter()
    for r in runs:
        phase_retry.update(r["retried_phases"])
    errors = Counter(norm_error(r["error"]) for r in runs if r["error"])
    error_examples = {norm_error(r["error"]): r["error"] for r in runs if r["error"]}

    qs = [dict(q, run_id=r["run_id"]) for r in runs for q in r["questions"]]
    waits = [q["wait_s"] for q in qs if q["wait_s"] is not None]

    streak = best = 0
    for r in finished:
        streak = streak + 1 if r["status"] == "completed" else 0
        best = max(best, streak)

    kpis = {
        "runs_total": len(runs),
        "runs_by_status": dict(by_status),
        "runs_by_kind": {k: dict(v) for k, v in sorted(by_kind.items())},
        "success_rate_pct": round(100 * len(completed) / len(finished), 1) if finished else None,
        "longest_success_streak": best,
        "abandoned_runs": abandoned,
        "cost_usd_total": round(sum(r["cost_usd"] for r in runs), 2),
        "cost_usd_per_completed_run": round(sum(r["cost_usd"] for r in completed) / len(completed), 2) if completed else None,
        "premium_requests_total": sum(r["premium_requests"] for r in runs),
        "tokens_total": sum(r["tokens_in"] + r["tokens_out"] for r in runs),
        "agent_invocations_total": sum(r["agent_invocations"] for r in runs),
        "duration_s_median": int(statistics.median(durations)) if durations else None,
        "duration_s_max": max(durations) if durations else None,
        "gate_failures_total": sum(g["failures"] for g in gates),
        "gate_failures_by_gate": gates,
        "phase_failures": dict(phase_fail.most_common(20)),
        "retries_total": sum(r["retries"] for r in runs),
        "retries_by_phase": dict(phase_retry.most_common(20)),
        "agent_transport_retries": sum(r["agent_retries"] for r in runs),
        "rate_limit_waits": sum(r["rate_limit_waits"] for r in runs),
        "questions_total": len(qs),
        "questions_by_kind": dict(Counter(q["kind"] for q in qs)),
        "questions_unanswered": sum(1 for q in qs if q["status"] == "open"),
        "approvals_rejected": sum(1 for q in qs if q["decision"] in ("reject", "revise")),
        "answer_wait_s_median": int(statistics.median(waits)) if waits else None,
        "runs_needing_a_person": sorted({q["run_id"] for q in qs}),
        "top_errors": [{"error": k, "count": v, "example": error_examples.get(k, "")[:300]} for k, v in errors.most_common(10)],
    }
    for r in runs:
        r.pop("_created", None)
    report = {"generated_at": now.isoformat(timespec="seconds"), "runs_dir": str(RUNS), "since_days": since_days,
              "skipped": dict(skipped), "kpis": kpis, "runs": runs, "questions": qs[:200]}

    md = [f"# Factory runs: KPIs (last {since_days} days)" if since_days > 0 else "# Factory runs: KPIs (all time)", ""]
    if not runs:
        md.append("No past runs to analyse.")
    else:
        md += [
            f"- runs: {len(runs)} ({', '.join(f'{k} {v}' for k, v in by_status.most_common())}); success rate "
            f"{kpis['success_rate_pct']}% of finished; longest success streak {best}",
            f"- cost: ${kpis['cost_usd_total']} total, ${kpis['cost_usd_per_completed_run']} per completed run; "
            f"{kpis['premium_requests_total']} premium requests; {kpis['tokens_total']:,} tokens",
            f"- duration: median {kpis['duration_s_median']} s, max {kpis['duration_s_max']} s",
            f"- gate failures: {kpis['gate_failures_total']}; retries: {kpis['retries_total']}; agent transport retries: "
            f"{kpis['agent_transport_retries']}; rate-limit waits: {kpis['rate_limit_waits']}",
            f"- questions to people: {len(qs)} ({kpis['questions_unanswered']} unanswered, {kpis['approvals_rejected']} approvals "
            f"rejected/revised), median answer wait {kpis['answer_wait_s_median']} s; runs that needed a person: "
            f"{len(kpis['runs_needing_a_person'])}",
            f"- abandoned (unfinished after 24 h): {', '.join(abandoned) or 'none'}",
            "", "## By kind (team/process or pipeline)", "",
            "| kind | " + " | ".join(sorted(by_status)) + " |", "|---|" + "---|" * len(by_status),
        ]
        for k, c in sorted(by_kind.items()):
            md.append(f"| {k} | " + " | ".join(str(c.get(s, 0)) for s in sorted(by_status)) + " |")
        md += ["", "## Gate failures", "", "| gate | failures | passes | runs | top reason |", "|---|---|---|---|---|"]
        for g in gates[:15]:
            top = g["top_reasons"][0]["reason"].replace("|", "/")[:120] if g["top_reasons"] else ""
            md.append(f"| {g['gate']} | {g['failures']} | {g['passes']} | {g['runs_affected']} | {top} |")
        if phase_retry:
            md += ["", "## Most retried phases", ""] + [f"- {k}: {v}" for k, v in phase_retry.most_common(10)]
        if errors:
            md += ["", "## Top run errors", ""] + [f"- ({v}x) {k}" for k, v in errors.most_common(8)]
    md_text = "\n".join(md) + "\n"

    run_dir = ctx.get("run_dir")
    if not run_dir:
        print(md_text, file=sys.stderr)
        emit(True, f"{len(runs)} runs analysed", detail={"kpis": {k: v for k, v in kpis.items() if not isinstance(v, list)}},
             vars={"retro_run_count": len(runs)})
    out = Path(run_dir) / "retro"
    out.mkdir(parents=True, exist_ok=True)
    (out / "kpis.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (out / "kpis.md").write_text(md_text, encoding="utf-8")
    emit(
        True,
        f"{len(runs)} runs analysed ({kpis['gate_failures_total']} gate failures, {len(qs)} questions to people)"
        if runs else "no past runs in the window: nothing to analyse",
        detail={"runs_by_status": dict(by_status), "skipped": dict(skipped)},
        artifacts={"kpis": str(out / "kpis.json"), "kpis_md": str(out / "kpis.md")},
        vars={"retro_run_count": len(runs)},
    )


main()
