"""Themes: colour presets and an accent on top of the studio's design tokens, in light AND dark.

The core studio has light and dark (chosen per browser). A preset here defines both variants, so
it works whichever the person picked; an accent colour replaces the brand colour in both. The
choice is a module setting: the Appearance page, ``PUT /api/modules/ux-themes/settings`` and
``factory theme …`` all change the same thing (agentic access parity).

``GET /api/m/ux-themes/theme`` -> {preset, accent, light: {token: css}, dark: {token: css}, presets: [...]}
"""

from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter

MODULE = "ux-themes"

# The design system's colour tokens a preset may set (index.css, `--color-<token>`).
TOKENS = ("page", "surface", "sunk", "hover", "rule", "rule-strong", "ink", "ink-2", "ink-3",
          "brand", "brand-ink", "brand-soft", "on-brand",
          "pass", "pass-soft", "warn", "warn-soft", "fail", "fail-soft", "run", "run-soft", "wait", "wait-soft")

PRESETS: dict[str, dict[str, Any]] = {
    "calm": {
        "label": "Calm",
        "description": "The factory's own look: quiet greys and a teal line.",
        "light": {}, "dark": {},
        "swatch": {"light": ["#f2f4f3", "#ffffff", "#1d2b2f", "#1f6f6a"], "dark": ["#121a1c", "#192325", "#e6eceb", "#4fb3aa"]},
    },
    "contrast": {
        "label": "High contrast",
        "description": "Black on white (or white on black), stronger lines; easier to read in bright light or with low vision.",
        "light": {"page": "#ffffff", "surface": "#ffffff", "sunk": "#f3f3f3", "hover": "#e9e9e9", "rule": "#b3b3b3", "rule-strong": "#6b6b6b",
                  "ink": "#000000", "ink-2": "#222222", "ink-3": "#474747", "brand": "#0a5550", "brand-ink": "#053a37", "brand-soft": "#d5ebe9", "on-brand": "#ffffff",
                  "pass": "#0a5c1f", "warn": "#7a4d00", "fail": "#a3201a", "run": "#1456a8", "wait": "#5233c4"},
        "dark": {"page": "#000000", "surface": "#0a0a0a", "sunk": "#050505", "hover": "#1c1c1c", "rule": "#5c5c5c", "rule-strong": "#8f8f8f",
                 "ink": "#ffffff", "ink-2": "#ebebeb", "ink-3": "#c4c4c4", "brand": "#5fd6cb", "brand-ink": "#9cebe3", "brand-soft": "#0e2e2b", "on-brand": "#001a18",
                 "pass": "#5fdc7c", "warn": "#f2bd55", "fail": "#ff8a82", "run": "#7fb8ff", "wait": "#bdb1ff"},
        "swatch": {"light": ["#ffffff", "#f3f3f3", "#000000", "#0a5550"], "dark": ["#000000", "#0a0a0a", "#ffffff", "#5fd6cb"]},
    },
    "solarized": {
        "label": "Solarized",
        "description": "Ethan Schoonover's low-glare palette: cream by day, deep teal by night.",
        "light": {"page": "#eee8d5", "surface": "#fdf6e3", "sunk": "#f6efdb", "hover": "#ebe4ce", "rule": "#e0d8c0", "rule-strong": "#c9c0a5",
                  "ink": "#073642", "ink-2": "#586e75", "ink-3": "#839496", "brand": "#268bd2", "brand-ink": "#1b6aa3", "brand-soft": "#e3ecec", "on-brand": "#fdf6e3"},
        "dark": {"page": "#00212b", "surface": "#002b36", "sunk": "#00252f", "hover": "#073642", "rule": "#0b3e4a", "rule-strong": "#1d5260",
                 "ink": "#eee8d5", "ink-2": "#93a1a1", "ink-3": "#6c8288", "brand": "#3a9ae0", "brand-ink": "#79bcec", "brand-soft": "#0a3a50", "on-brand": "#fdf6e3"},
        "swatch": {"light": ["#eee8d5", "#fdf6e3", "#073642", "#268bd2"], "dark": ["#00212b", "#002b36", "#eee8d5", "#3a9ae0"]},
    },
    "paper": {
        "label": "Paper",
        "description": "Warm off-white and ink brown, with a terracotta accent.",
        "light": {"page": "#f3efe8", "surface": "#fffdf9", "sunk": "#f8f4ee", "hover": "#eee8df", "rule": "#e4ddd1", "rule-strong": "#cfc5b6",
                  "ink": "#2b2620", "ink-2": "#695f53", "ink-3": "#998e80", "brand": "#a94f28", "brand-ink": "#86391a", "brand-soft": "#f5e5da", "on-brand": "#ffffff"},
        "dark": {"page": "#1a1714", "surface": "#221e1a", "sunk": "#1d1a16", "hover": "#2d2822", "rule": "#37312a", "rule-strong": "#4b433a",
                 "ink": "#efe8de", "ink-2": "#b9ae9f", "ink-3": "#8b8073", "brand": "#e0895c", "brand-ink": "#f0ad88", "brand-soft": "#3a2619", "on-brand": "#1f120a"},
        "swatch": {"light": ["#f3efe8", "#fffdf9", "#2b2620", "#a94f28"], "dark": ["#1a1714", "#221e1a", "#efe8de", "#e0895c"]},
    },
    "slate": {
        "label": "Slate",
        "description": "Cool blue-greys with an indigo accent.",
        "light": {"page": "#f0f2f6", "surface": "#ffffff", "sunk": "#f6f7fa", "hover": "#eaedf2", "rule": "#dce1e8", "rule-strong": "#c3cad4",
                  "ink": "#1a2330", "ink-2": "#55606f", "ink-3": "#85909e", "brand": "#3b57d0", "brand-ink": "#2d45a8", "brand-soft": "#e4e9fb", "on-brand": "#ffffff"},
        "dark": {"page": "#10141a", "surface": "#171c24", "sunk": "#13181f", "hover": "#202733", "rule": "#29313d", "rule-strong": "#3a4452",
                 "ink": "#e3e7ee", "ink-2": "#a1abb8", "ink-3": "#727d8b", "brand": "#7d95f0", "brand-ink": "#a8b8f6", "brand-soft": "#1e2742", "on-brand": "#0c1330"},
        "swatch": {"light": ["#f0f2f6", "#ffffff", "#1a2330", "#3b57d0"], "dark": ["#10141a", "#171c24", "#e3e7ee", "#7d95f0"]},
    },
}
DEFAULT = "calm"
LEGACY = {"dark": "calm", "light": "calm"}  # the old presets were single-mode
ACCENTS = ["#1f6f6a", "#2370cd", "#3b57d0", "#7c3aed", "#c0367a", "#c2410c", "#a16207", "#15803d"]
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def preset_id(value: Any) -> str:
    v = str(value or "").strip().lower()
    v = LEGACY.get(v, v)
    return v if v in PRESETS else DEFAULT


def _luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def accent_tokens(accent: str) -> dict[str, dict[str, str]]:
    """The brand tokens for an accent colour, derived for light and for dark."""
    a = accent.strip()
    if not a:
        return {"light": {}, "dark": {}}
    on_light = "#ffffff"
    if _HEX.match(a) and _luminance(a) > 0.42:
        on_light = "#111111"
    return {
        "light": {
            "brand": a,
            "brand-ink": f"color-mix(in srgb, {a} 78%, black)",
            "brand-soft": f"color-mix(in srgb, {a} 13%, var(--color-surface))",
            "on-brand": on_light,
        },
        "dark": {
            "brand": f"color-mix(in srgb, {a} 78%, white)",
            "brand-ink": f"color-mix(in srgb, {a} 55%, white)",
            "brand-soft": f"color-mix(in srgb, {a} 22%, var(--color-surface))",
            "on-brand": f"color-mix(in srgb, {a} 22%, black)",
        },
    }


def parse_custom(text: str) -> dict[str, dict[str, str]]:
    """`name: value` for both modes, `light.name: value` or `dark.name: value` for one."""
    out: dict[str, dict[str, str]] = {"light": {}, "dark": {}}
    for line in str(text or "").splitlines():
        if ":" not in line or line.strip().startswith("#"):
            continue
        k, v = line.split(":", 1)
        k, v = k.strip().removeprefix("--color-"), v.strip().rstrip(";")
        if not v or any(ch in v for ch in "{}<>"):
            continue
        modes = ["light", "dark"]
        if "." in k:
            m, k = k.split(".", 1)
            if m in modes:
                modes = [m]
        if k in TOKENS or k.startswith("series-"):
            for m in modes:
                out[m][k] = v
    return out


def current() -> dict[str, Any]:
    from swarm import factory, modules  # noqa: PLC0415

    cfg = factory.config()
    start = cfg.theme or {}
    raw = modules.module_setting(MODULE, "preset", None) or start.get("preset") or cfg.answer(MODULE, "preset", DEFAULT)
    pid = preset_id(raw)
    accent = str(modules.module_setting(MODULE, "accent", "") or start.get("accent") or "").strip()
    if any(ch in accent for ch in ";{}<>\"'"):
        accent = ""  # not a colour; never let a setting break out of the stylesheet
    p = PRESETS[pid]
    light, dark = dict(p["light"]), dict(p["dark"])
    acc = accent_tokens(accent)
    light.update(acc["light"])
    dark.update(acc["dark"])
    custom = parse_custom(modules.module_setting(MODULE, "custom", "") or "")
    light.update(custom["light"])
    dark.update(custom["dark"])
    return {
        "preset": pid, "accent": accent, "light": light, "dark": dark,
        "presets": [{"id": k, "label": v["label"], "description": v["description"], "swatch": v["swatch"]} for k, v in PRESETS.items()],
        "accents": ACCENTS,
    }


def css(theme: dict[str, Any]) -> str:
    """The stylesheet the studio applies: light on :root, dark on [data-theme=dark]."""
    def block(sel: str, vals: dict[str, str]) -> str:
        return sel + " {" + "".join(f" --color-{k}: {v};" for k, v in vals.items()) + " }"

    return "\n".join([block(":root:root", theme["light"]), block(':root:root[data-theme="dark"]', theme["dark"])])


def register(ctx) -> None:
    from swarm import modules  # noqa: PLC0415

    ctx.set_settings({
        "preset": {"type": "choice", "default": preset_id(ctx.answer("preset", DEFAULT)), "choices": list(PRESETS), "label": "Theme",
                   "help": "Each theme has a light and a dark variant; light or dark is chosen per browser."},
        "accent": {"type": "string", "default": "", "label": "Accent colour", "help": "Any CSS colour (e.g. #7c3aed); empty = the theme's own."},
        "custom": {"type": "text", "default": "", "label": "Colour overrides",
                   "help": "One per line: `surface: #fbfbfa` for both variants, `dark.page: #0e1416` for one. Names: " + ", ".join(TOKENS) + "."},
    })
    r = APIRouter()

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True}

    @r.get("/theme")
    def theme() -> dict[str, Any]:
        t = current()
        t["css"] = css(t)
        return t

    ctx.add_router(r)

    def setup(p):
        sub = p.add_subparsers(dest="op", required=True)
        s = sub.add_parser("set", help="pick a theme")
        s.add_argument("preset", choices=sorted(set(PRESETS) | set(LEGACY)))
        a = sub.add_parser("accent", help='accent colour, e.g. "#7c3aed" ("" = the theme\'s own)')
        a.add_argument("colour")
        sub.add_parser("show")
        sub.add_parser("list", help="the themes there are")

    def run(args) -> int:
        if args.op == "list":
            for k, v in PRESETS.items():
                print(f"{k:<10} {v['label']}: {v['description']}")
            return 0
        if args.op == "set":
            modules.save_module_settings(MODULE, {"preset": preset_id(args.preset)})
        elif args.op == "accent":
            colour = args.colour.strip()
            if colour and any(ch in colour for ch in ";{}<>"):
                print("error: not a CSS colour")
                return 2
            modules.save_module_settings(MODULE, {"accent": colour})
        t = current()
        print(json.dumps({"preset": t["preset"], "accent": t["accent"], "light": t["light"], "dark": t["dark"]}, indent=2))
        return 0

    ctx.add_command("theme", "show or change the factory UI theme (set <theme> | accent <colour> | list | show)", setup, run)
