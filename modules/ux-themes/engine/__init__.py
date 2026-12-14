"""Themes: presets of the studio's CSS colour variables, as a module setting."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

MODULE = "ux-themes"

PRESETS: dict[str, dict[str, str]] = {
    "dark": {},
    "light": {"bg": "#f7f7f5", "panel": "#ffffff", "panel-2": "#f0f0ec", "line": "#e2e2dc", "line-2": "#d3d3cb",
              "ink": "#1d2026", "ink-2": "#4b525d", "ink-3": "#7d8591", "accent": "#c2410c", "accent-2": "#ea580c"},
    "contrast": {"bg": "#000000", "panel": "#0a0a0a", "panel-2": "#141414", "line": "#5a5a5a", "line-2": "#8a8a8a",
                 "ink": "#ffffff", "ink-2": "#e6e6e6", "ink-3": "#bdbdbd", "accent": "#ffd400", "accent-2": "#fff07a"},
    "solarized": {"bg": "#002b36", "panel": "#073642", "panel-2": "#0b3f4d", "line": "#1b4b57", "line-2": "#2a5d69",
                  "ink": "#eee8d5", "ink-2": "#93a1a1", "ink-3": "#657b83", "accent": "#b58900", "accent-2": "#cb4b16"},
}


def current() -> dict[str, Any]:
    from swarm import factory, modules  # noqa: PLC0415

    cfg = factory.config()
    start = cfg.theme or {}
    preset = modules.module_setting(MODULE, "preset", None) or start.get("preset") or cfg.answer(MODULE, "preset", "dark")
    accent = modules.module_setting(MODULE, "accent", "") or start.get("accent") or ""
    colours = dict(PRESETS.get(preset, {}))
    if accent:
        colours["accent"] = accent
    extra = modules.module_setting(MODULE, "custom", "") or ""
    for line in str(extra).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            colours[k.strip().removeprefix("--color-")] = v.strip()
    return {"preset": preset, "accent": accent, "colours": colours, "presets": sorted(PRESETS)}


def register(ctx) -> None:
    from swarm import modules  # noqa: PLC0415

    ctx.set_settings({
        "preset": {"type": "choice", "default": ctx.answer("preset", "dark") or "dark", "choices": sorted(PRESETS), "label": "Theme"},
        "accent": {"type": "string", "default": "", "label": "Accent colour", "help": "Any CSS colour; empty = the theme's own."},
        "custom": {"type": "text", "default": "", "label": "Colour overrides", "help": "One per line, e.g. `bg: #101418` (names: bg, panel, panel-2, line, line-2, ink, ink-2, ink-3, accent, accent-2, ok, warn, err, run, wait)."},
    })
    r = APIRouter()

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True}

    @r.get("/theme")
    def theme() -> dict[str, Any]:
        return current()

    ctx.add_router(r)

    def setup(p):
        sub = p.add_subparsers(dest="op", required=True)
        s = sub.add_parser("set")
        s.add_argument("preset", choices=sorted(PRESETS))
        a = sub.add_parser("accent")
        a.add_argument("colour")
        sub.add_parser("show")

    def run(args) -> int:
        if args.op == "set":
            modules.save_module_settings(MODULE, {"preset": args.preset})
        elif args.op == "accent":
            modules.save_module_settings(MODULE, {"accent": args.colour})
        import json  # noqa: PLC0415

        print(json.dumps(current(), indent=2))
        return 0

    ctx.add_command("theme", "show or change the factory UI theme (set <preset> | accent <colour> | show)", setup, run)
