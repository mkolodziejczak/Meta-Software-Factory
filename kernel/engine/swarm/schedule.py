"""Cron schedules for recipes — pure functions, the server calls them once a minute.

A recipe with ``schedule: "0 7 * * 1-5"`` fires at 07:00 on weekdays in the studio's
timezone. A firing that was missed (server down) is caught up once if it is less than
``grace`` old; older ones are skipped, not replayed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from croniter import croniter

DEFAULT_GRACE = timedelta(hours=6)


def valid(expr: str) -> bool:
    expr = (expr or "").strip()
    return bool(expr) and croniter.is_valid(expr)


def describe(expr: str) -> str:
    """A short human reading of the common shapes; falls back to the expression."""
    expr = (expr or "").strip()
    if not valid(expr):
        return "not scheduled" if not expr else f"invalid: {expr}"
    m, h, dom, mon, dow = expr.split()[:5]
    days = {"*": "every day", "1-5": "weekdays", "0,6": "weekends", "6,0": "weekends", "1": "Mondays", "2": "Tuesdays", "3": "Wednesdays", "4": "Thursdays", "5": "Fridays", "6": "Saturdays", "0": "Sundays", "7": "Sundays"}
    if dom == "*" and mon == "*" and m.isdigit() and h.isdigit():
        return f"{days.get(dow, 'days ' + dow)} at {int(h):02d}:{int(m):02d}"
    return expr


def _tz(name: str) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(name) if name else timezone.utc
    except Exception:  # noqa: BLE001
        return timezone.utc


def next_fire(expr: str, after: datetime, tz: str) -> datetime | None:
    if not valid(expr):
        return None
    zone = _tz(tz)
    local = after.astimezone(zone).replace(tzinfo=None)  # croniter mangles ZoneInfo-aware inputs; go naive-local
    return croniter(expr.strip(), local).get_next(datetime).replace(tzinfo=zone).astimezone(timezone.utc)


def last_due(expr: str, now: datetime, tz: str) -> datetime | None:
    """The most recent scheduled instant at or before `now`."""
    if not valid(expr):
        return None
    zone = _tz(tz)
    local = now.astimezone(zone).replace(tzinfo=None)
    return croniter(expr.strip(), local + timedelta(seconds=1)).get_prev(datetime).replace(tzinfo=zone).astimezone(timezone.utc)


@dataclass
class Due:
    id: str
    at: datetime  # the scheduled instant being honoured


def due(schedules: dict[str, str], last_fired: dict[str, str], now: datetime, tz: str, grace: timedelta = DEFAULT_GRACE) -> list[Due]:
    """Which schedules should fire now. `last_fired` maps id → ISO instant of the last
    honoured firing; an entry fires once per scheduled instant, never twice."""
    out: list[Due] = []
    for rid, expr in schedules.items():
        at = last_due(expr, now, tz)
        if at is None or now - at > grace:
            continue
        prev = last_fired.get(rid)
        if prev:
            try:
                p = datetime.fromisoformat(prev)
                if p.tzinfo is None:
                    p = p.replace(tzinfo=timezone.utc)
                if p >= at:
                    continue
            except ValueError:
                pass
        out.append(Due(rid, at))
    return out


# A firing this long after its slot counts as missed (the server was down or busy).
LATE_AFTER = timedelta(minutes=10)


def decide(*, on_overlap: str, on_missed: str, at: datetime, now: datetime, active: bool) -> str:
    """What to do with a due firing: ``launch``, ``skip`` (overlap), ``queue`` (after
    the active run) or ``missed`` (too late and the recipe says skip)."""
    if on_missed == "skip" and now - at > LATE_AFTER:
        return "missed"
    if active:
        return {"skip": "skip", "queue": "queue"}.get(on_overlap, "launch")
    return "launch"
