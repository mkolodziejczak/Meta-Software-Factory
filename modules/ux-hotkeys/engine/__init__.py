"""Hotkeys: a remappable key sequence -> page (or action) map, stored as a module setting.

Routes (``/api/m/ux-hotkeys``): ``GET /bindings`` (the merged map), ``GET /keymap`` (each binding
with its label and default, and the pages there are), ``PUT /bindings`` (the whole map; stored as
changes over the defaults). CLI: ``factory hotkeys [--set KEYS TARGET] [--unset KEYS] [--reset]``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

MODULE = "ux-hotkeys"
DEFAULT: dict[str, str] = {
    "g h": "/", "g w": "/work", "n": "/work/new", "g i": "/inbox", "g c": "/ask", "g a": "/activity",
    "g q": "/quality", "g s": "/spend", "g p": "/project", "g f": "/factory", "?": "help",
}
# The factory app's pages, in the words of its navigation.
DESTINATIONS: dict[str, str] = {
    "/": "Home", "/work": "Work", "/work/new": "New work", "/inbox": "Inbox", "/ask": "Ask the team",
    "/backlog": "Backlog", "/activity": "Activity", "/quality": "Quality", "/spend": "Spend", "/schedules": "Schedules",
    "/project": "Project", "/factory": "Factory", "/factory/workflows": "Workflows", "/factory/roles": "Roles",
    "/factory/rules": "Rules", "/factory/modules": "Modules", "/factory/settings": "Settings", "help": "Show the shortcuts",
}
_KEY = re.compile(r"^(?:[!-~]|Escape|Enter|Tab|Backspace|ArrowUp|ArrowDown|ArrowLeft|ArrowRight)$")


def _overrides() -> dict[str, str]:
    from swarm import modules  # noqa: PLC0415

    raw = modules.module_setting(MODULE, "bindings", "") or ""
    try:
        data = json.loads(raw) if str(raw).strip() else {}
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def bindings() -> dict[str, str]:
    out = dict(DEFAULT)
    out.update(_overrides())
    return {k: v for k, v in out.items() if v}


def check(keys: str, target: str) -> str | None:
    """Why a binding is not valid, or None."""
    parts = keys.split()
    if not parts or len(parts) > 3:
        return f"“{keys}”: use one to three keys separated by spaces, like “g h”"
    bad = [p for p in parts if not _KEY.match(p)]
    if bad:
        return f"“{keys}”: {', '.join(bad)} is not a single key"
    if target != "help" and not target.startswith("/"):
        return f"“{keys}”: the target must be a page path starting with / (or help)"
    return None


def diff(full: dict[str, str]) -> dict[str, str]:
    """The stored form: what differs from the defaults ("" removes a default)."""
    out = {k: v for k, v in full.items() if DEFAULT.get(k) != v}
    for k in DEFAULT:
        if k not in full:
            out[k] = ""
    return out


def save(full: dict[str, str]) -> dict[str, str]:
    from swarm import modules  # noqa: PLC0415

    clean = {" ".join(k.split()): v.strip() for k, v in full.items() if k.strip() and v.strip()}
    problems = [p for p in (check(k, v) for k, v in clean.items()) if p]
    if problems:
        raise ValueError("; ".join(problems))
    # A sequence that starts another one would never be reached (e.g. "g" and "g h").
    for k in clean:
        for other in clean:
            if other != k and other.startswith(k + " "):
                raise ValueError(f"“{k}” starts “{other}”, so “{other}” could never be typed; change one of them")
    modules.save_module_settings(MODULE, {"bindings": json.dumps(diff(clean))})
    return bindings()


def keymap() -> dict[str, Any]:
    b = bindings()
    rows = [{"keys": k, "target": v, "label": DESTINATIONS.get(v, v), "default": DEFAULT.get(k), "changed": DEFAULT.get(k) != v} for k, v in b.items()]
    removed = [{"keys": k, "target": v, "label": DESTINATIONS.get(v, v)} for k, v in DEFAULT.items() if k not in b]
    return {"bindings": rows, "removed_defaults": removed, "defaults": DEFAULT,
            "destinations": [{"target": t, "label": label} for t, label in DESTINATIONS.items()]}


class Bindings(BaseModel):
    bindings: dict[str, str]


def register(ctx) -> None:
    ctx.set_settings({
        "bindings": {"type": "text", "default": "", "label": "Advanced: changes over the defaults (JSON)",
                     "help": 'Changes over the defaults, e.g. {"g b": "/backlog", "n": ""} ("" removes one). Sequences are space-separated keys.'},
    })
    r = APIRouter()

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True}

    @r.get("/bindings")
    def get_bindings() -> dict[str, str]:
        return bindings()

    @r.get("/keymap")
    def get_keymap() -> dict[str, Any]:
        return keymap()

    @r.put("/bindings")
    def put_bindings(body: Bindings) -> dict[str, Any]:
        try:
            save(body.bindings)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return keymap()

    ctx.add_router(r)

    def setup(p):
        p.add_argument("--set", nargs=2, metavar=("KEYS", "TARGET"), help='e.g. --set "g b" /backlog')
        p.add_argument("--unset", metavar="KEYS", help='remove a binding, e.g. --unset "g q"')
        p.add_argument("--reset", action="store_true", help="back to the defaults")

    def run(args) -> int:
        from swarm import modules  # noqa: PLC0415

        try:
            if args.reset:
                modules.save_module_settings(MODULE, {"bindings": ""})
            if args.set or args.unset:
                full = bindings()
                if args.unset:
                    full.pop(" ".join(args.unset.split()), None)
                if args.set:
                    full[" ".join(args.set[0].split())] = args.set[1]
                save(full)
        except ValueError as exc:
            print(f"error: {exc}")
            return 2
        for k, v in bindings().items():
            print(f"{k:<6} {DESTINATIONS.get(v, v)}" + (f"  ({v})" if v in DESTINATIONS and v != "help" else ""))
        return 0

    ctx.add_command("hotkeys", "show or change the UI's keyboard shortcuts", setup, run)
