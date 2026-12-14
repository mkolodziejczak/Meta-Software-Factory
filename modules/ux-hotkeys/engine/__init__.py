"""Hotkeys: a remappable key -> route/action map, stored as a module setting."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter

MODULE = "ux-hotkeys"
DEFAULT = {
    "g r": "/runs", "g i": "/inbox", "g t": "/", "g p": "/processes", "g s": "/settings",
    "g c": "/chat", "n": "/launch?start=1", "?": "help",
}


def bindings() -> dict[str, str]:
    from swarm import modules  # noqa: PLC0415

    raw = modules.module_setting(MODULE, "bindings", "") or ""
    out = dict(DEFAULT)
    try:
        out.update(json.loads(raw) if raw.strip() else {})
    except ValueError:
        pass
    return {k: v for k, v in out.items() if v}


def register(ctx) -> None:
    from swarm import modules  # noqa: PLC0415

    ctx.set_settings({
        "bindings": {"type": "text", "default": "", "label": "Key bindings (JSON)",
                     "help": 'Merged over the defaults, e.g. {"g b": "/backlog", "n": ""} ("" removes one). Sequences are space-separated keys.'},
    })
    r = APIRouter()

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True}

    @r.get("/bindings")
    def get_bindings() -> dict[str, str]:
        return bindings()

    ctx.add_router(r)

    def setup(p):
        p.add_argument("--set", nargs=2, metavar=("KEYS", "TARGET"), help='e.g. --set "g b" /backlog')

    def run(args) -> int:
        if args.set:
            current = json.loads(modules.module_setting(MODULE, "bindings", "") or "{}")
            current[args.set[0]] = args.set[1]
            modules.save_module_settings(MODULE, {"bindings": json.dumps(current)})
        print(json.dumps(bindings(), indent=2))
        return 0

    ctx.add_command("hotkeys", "show or change the UI's keyboard shortcuts", setup, run)
