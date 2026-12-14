"""Deterministic brand + accessibility validator for the landing-page variants.

For every variant in ``variants/variants.json`` (or every folder under ``variants/``) it reads
``variants/<id>/index.html`` plus its local stylesheets and ``<style>`` blocks, and checks:

Brand (against ``brand/brand_tokens.json``)
  - color_not_in_tokens: every hex / rgb() / hsl() / named colour in CSS, inline styles and SVG
    colour attributes is a token colour (alpha ignored: a translucent token colour is fine).
  - font_not_in_tokens: every font family is a token family, a listed fallback, or a CSS generic.
Accessibility
  - contrast: text colour vs its effective background meets WCAG AA (4.5:1, 3:1 for large text),
    computed with a small cascade (type/class/id/attribute selectors, descendant and child
    combinators, custom properties, inheritance; gradients use their worst colour stop).
  - lang, title, viewport, main_landmark (exactly one), h1_count (exactly one), heading_order
    (no skipped level going down), img_alt, form_label, accessible_name (buttons and links).
  - missing_page / missing_stylesheet.

Writes ``validation/validation.json`` and ``validation/validation_report.md``; sets
``vars.design_violations`` (total), ``vars.design_violations_by_variant``. Passes when there are
no violations. With ``--tokens-only`` it only checks that the brand tokens are usable.

Limits (by design, stated in the report): state pseudo-classes (:hover, :focus...),
pseudo-elements, sibling combinators and :is()/:where() are not evaluated for contrast; text over
images cannot be verified and is reported as a warning.

Stdlib only. Prints one JSON verdict line last.
"""

from __future__ import annotations

import colorsys
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError, ValueError):
        pass

TOKENS_REL = "brand/brand_tokens.json"
LIST_REL = "variants/variants.json"
VARIANTS_REL = "variants"
REPORT_JSON_REL = "validation/validation.json"
REPORT_MD_REL = "validation/validation_report.md"
MAX_LISTED = 200

GENERIC_FONTS = {
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-serif", "ui-sans-serif",
    "ui-monospace", "ui-rounded", "emoji", "math", "fangsong", "inherit", "initial", "unset", "revert",
    "revert-layer",
}
COLOR_KEYWORDS_OK = {"transparent", "currentcolor", "inherit", "initial", "unset", "none", "revert", "revert-layer"}
NAMED_COLORS = {
    "white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0), "green": (0, 128, 0), "blue": (0, 0, 255),
    "yellow": (255, 255, 0), "orange": (255, 165, 0), "purple": (128, 0, 128), "gray": (128, 128, 128),
    "grey": (128, 128, 128), "silver": (192, 192, 192), "navy": (0, 0, 128), "teal": (0, 128, 128),
    "maroon": (128, 0, 0), "olive": (128, 128, 0), "lime": (0, 255, 0), "aqua": (0, 255, 255),
    "cyan": (0, 255, 255), "fuchsia": (255, 0, 255), "magenta": (255, 0, 255), "pink": (255, 192, 203),
    "brown": (165, 42, 42), "gold": (255, 215, 0), "indigo": (75, 0, 130), "violet": (238, 130, 238),
    "crimson": (220, 20, 60), "coral": (255, 127, 80), "salmon": (250, 128, 114), "tomato": (255, 99, 71),
    "khaki": (240, 230, 140), "beige": (245, 245, 220), "ivory": (255, 255, 240), "lavender": (230, 230, 250),
    "plum": (221, 160, 221), "orchid": (218, 112, 214), "tan": (210, 180, 140), "chocolate": (210, 105, 30),
    "darkgray": (169, 169, 169), "darkgrey": (169, 169, 169), "lightgray": (211, 211, 211),
    "lightgrey": (211, 211, 211), "dimgray": (105, 105, 105), "slategray": (112, 128, 144),
    "whitesmoke": (245, 245, 245), "gainsboro": (220, 220, 220), "skyblue": (135, 206, 235),
    "steelblue": (70, 130, 180), "royalblue": (65, 105, 225), "darkblue": (0, 0, 139),
    "darkgreen": (0, 100, 0), "darkred": (139, 0, 0), "firebrick": (178, 34, 34), "hotpink": (255, 105, 180),
    "turquoise": (64, 224, 208), "midnightblue": (25, 25, 112), "rebeccapurple": (102, 51, 153),
    "aliceblue": (240, 248, 255), "ghostwhite": (248, 248, 255), "snow": (255, 250, 250),
    "linen": (250, 240, 230), "mintcream": (245, 255, 250), "honeydew": (240, 255, 240),
}
COLOR_PROPS = (
    "color", "background", "background-color", "border", "border-color", "border-top", "border-right",
    "border-bottom", "border-left", "border-top-color", "border-right-color", "border-bottom-color",
    "border-left-color", "outline", "outline-color", "fill", "stroke", "box-shadow", "text-shadow",
    "text-decoration", "text-decoration-color", "caret-color", "accent-color", "column-rule",
    "column-rule-color", "background-image",
)
STATE_PSEUDO = {"hover", "focus", "active", "focus-visible", "focus-within", "visited", "target", "checked",
                "disabled", "enabled", "invalid", "valid", "placeholder-shown"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP_TEXT = {"script", "style", "noscript", "template", "head", "title", "svg"}
HEADING_FACTOR = {"h1": 2.0, "h2": 1.5, "h3": 1.17, "h4": 1.0, "h5": 0.83, "h6": 0.67, "small": 0.83}
BOLD_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "b", "strong", "th"}

HEX_RE = re.compile(r"#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})\b")
FUNC_RE = re.compile(r"\b(rgba?|hsla?)\(\s*([^()]*)\)", re.I)
VAR_RE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*((?:[^()]|\([^()]*\))*))?\)")
URL_RE = re.compile(r"url\((?:[^()]|\([^()]*\))*\)", re.I)
WORD_RE = re.compile(r"(?<![\w#-])([a-zA-Z]+)(?![\w(-])")

RGB = tuple[float, float, float]


# ---------------------------------------------------------------------------
# verdict
# ---------------------------------------------------------------------------

def verdict(passed: bool, reason: str, **kw: Any) -> None:
    out = {"passed": passed, "reason": reason, "detail": kw.get("detail") or {},
           "artifacts": kw.get("artifacts") or {}, "vars": kw.get("vars") or {}}
    print(json.dumps(out, default=str), flush=True)
    sys.exit(0)


# ---------------------------------------------------------------------------
# colours
# ---------------------------------------------------------------------------

def _num(tok: str, scale: float) -> float:
    tok = tok.strip()
    if tok.endswith("%"):
        return float(tok[:-1]) * scale / 100.0
    return float(tok)


def parse_color(text: str) -> tuple[float, float, float, float] | None:
    """One colour literal → (r, g, b, a); None when it is not a colour we understand."""
    t = text.strip().lower()
    m = HEX_RE.fullmatch(t)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)
    m = FUNC_RE.fullmatch(t)
    if m:
        kind, args = m.group(1), m.group(2)
        parts = [p for p in re.split(r"[\s,/]+", args.strip()) if p]
        try:
            if kind.startswith("rgb") and len(parts) >= 3:
                r, g, b = (_num(p, 255) for p in parts[:3])
                a = _num(parts[3], 1) if len(parts) > 3 else 1.0
                return (r, g, b, a)
            if kind.startswith("hsl") and len(parts) >= 3:
                hue = float(re.sub(r"deg$", "", parts[0])) / 360.0
                s, li = _num(parts[1], 1), _num(parts[2], 1)
                r, g, b = colorsys.hls_to_rgb(hue % 1.0, li, s)
                a = _num(parts[3], 1) if len(parts) > 3 else 1.0
                return (r * 255, g * 255, b * 255, a)
        except ValueError:
            return None
    if t in NAMED_COLORS:
        r, g, b = NAMED_COLORS[t]
        return (r, g, b, 1.0)
    return None


def color_literals(value: str, colorish: bool) -> list[str]:
    """Colour literals in a CSS value (url() contents ignored)."""
    v = URL_RE.sub(" ", value)
    v_no_func = VAR_RE.sub(" ", v)
    found = [m.group(0) for m in HEX_RE.finditer(v_no_func)]
    found += [m.group(0) for m in FUNC_RE.finditer(v_no_func)]
    if colorish:
        stripped = FUNC_RE.sub(" ", v_no_func)
        found += [w for w in WORD_RE.findall(stripped) if w.lower() in NAMED_COLORS]
    return found


def key_rgb(rgba: tuple[float, float, float, float]) -> tuple[int, int, int]:
    return (round(rgba[0]), round(rgba[1]), round(rgba[2]))


def color_allowed(c: tuple[float, float, float, float], allowed: set[tuple[int, int, int]]) -> bool:
    """A token colour (any alpha), or translucent black/white (shadows, overlays)."""
    k = key_rgb(c)
    return k in allowed or (c[3] < 1.0 and k in ((0, 0, 0), (255, 255, 255)))


def hexs(rgb: RGB | tuple[float, ...]) -> str:
    return "#%02x%02x%02x" % (round(rgb[0]), round(rgb[1]), round(rgb[2]))


def blend(fg: tuple[float, float, float, float], bg: RGB) -> RGB:
    a = max(0.0, min(1.0, fg[3]))
    return (fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a))


def luminance(rgb: RGB) -> float:
    def ch(c: float) -> float:
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])


def contrast(a: RGB, b: RGB) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------------------
# tokens
# ---------------------------------------------------------------------------

def norm_font(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().strip("'\"").strip()).lower()


def load_tokens(path: Path) -> tuple[dict, list[str], list[str]]:
    """→ (tokens, problems, warnings)."""
    problems: list[str] = []
    warnings: list[str] = []
    try:
        tokens = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, [f"brand tokens unreadable at {path}: {exc}"], []
    if not isinstance(tokens, dict):
        return {}, ["brand tokens are not a JSON object"], []
    colors = tokens.get("colors")
    if not isinstance(colors, dict):
        problems.append("brand tokens have no 'colors' object")
        colors = {}
    for key in ("primary", "background", "text"):
        if not colors.get(key):
            problems.append(f"colors.{key} is missing (required)")
    for key, val in colors.items():
        if val is None:
            continue
        if not isinstance(val, str) or not HEX_RE.fullmatch(val.strip()):
            problems.append(f"colors.{key} = {val!r} is not a hex colour")
    typo = tokens.get("typography") if isinstance(tokens.get("typography"), dict) else {}
    for key in ("heading", "body"):
        fam = (typo.get(key) or {}).get("family") if isinstance(typo.get(key), dict) else None
        if not fam:
            problems.append(f"typography.{key}.family is missing (required)")
    for pair in tokens.get("text_pairs") or []:
        if not isinstance(pair, dict):
            continue
        fg, bg = colors.get(pair.get("fg")), colors.get(pair.get("bg"))
        if not fg or not bg:
            warnings.append(f"text_pair {pair} names a colour that is not set")
            continue
        cf, cb = parse_color(fg), parse_color(bg)
        if cf and cb:
            ratio = contrast(cf[:3], cb[:3])
            if ratio < 4.5:
                warnings.append(f"text_pair {pair.get('fg')} on {pair.get('bg')} is {ratio:.2f}:1 (< 4.5:1 for body text)")
    if colors.get("text") and colors.get("background"):
        cf, cb = parse_color(colors["text"]), parse_color(colors["background"])
        if cf and cb and contrast(cf[:3], cb[:3]) < 4.5:
            problems.append(f"colors.text on colors.background is {contrast(cf[:3], cb[:3]):.2f}:1 - body text cannot meet WCAG AA")
    return tokens, problems, warnings


def allowed_sets(tokens: dict) -> tuple[set[tuple[int, int, int]], set[str]]:
    colors = set()
    for val in (tokens.get("colors") or {}).values():
        c = parse_color(val) if isinstance(val, str) else None
        if c:
            colors.add(key_rgb(c))
    fonts = set(GENERIC_FONTS)
    for spec in (tokens.get("typography") or {}).values():
        if not isinstance(spec, dict):
            continue
        if spec.get("family"):
            fonts.add(norm_font(str(spec["family"])))
        for fb in spec.get("fallbacks") or []:
            fonts.add(norm_font(str(fb)))
    return colors, fonts


# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------

def split_decls(block: str) -> list[tuple[str, str]]:
    out, depth, cur = [], 0, ""
    for ch in block:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == ";" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    decls = []
    for d in out:
        if ":" not in d:
            continue
        prop, _, val = d.partition(":")
        prop = prop.strip()
        val = re.sub(r"!\s*important\s*$", "", val.strip(), flags=re.I).strip()
        if prop and val:
            decls.append((prop if prop.startswith("--") else prop.lower(), val))
    return decls


def parse_css(css: str) -> list[tuple[str, list[tuple[str, str]]]]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selector = m.group(1).split(";")[-1].strip()
        rules.append((selector, split_decls(m.group(2))))
    return rules


def resolve_vars(value: str, props: dict[str, str], depth: int = 0) -> str:
    if depth > 8 or "var(" not in value:
        return value

    def sub(m: re.Match[str]) -> str:
        name, fallback = m.group(1), m.group(2)
        if name in props:
            return resolve_vars(props[name], props, depth + 1)
        return resolve_vars(fallback or "", props, depth + 1)

    return resolve_vars(VAR_RE.sub(sub, value), props, depth + 1) if VAR_RE.search(value) else value


def font_families(prop: str, value: str) -> list[str]:
    if "var(" in value:
        return []
    if prop == "font":
        m = re.search(r"(?:^|\s)[\d.]+(?:px|r?em|%|pt|vw|vh|ch|ex)(?:\s*/\s*[\w.%-]+)?\s+(.+)$", value.strip())
        if not m:
            return []
        value = m.group(1)
    return [f for f in (norm_font(x) for x in value.split(",")) if f]


def is_font_prop(prop: str) -> bool:
    if prop in ("font-family", "font"):
        return True
    return prop.startswith("--") and "font" in prop.lower() and not any(
        k in prop.lower() for k in ("size", "weight", "style", "variant", "stretch", "feature", "line", "scale", "leading", "tracking"))


# ---------------------------------------------------------------------------
# selectors
# ---------------------------------------------------------------------------

ATTR_RE = re.compile(r"\s*([\w-]+)\s*(?:([~|^$*]?=)\s*['\"]?([^'\"]*)['\"]?)?\s*")
COMPOUND_RE = re.compile(r"(\*|[a-zA-Z][\w-]*)|(\.[\w-]+)|(#[\w-]+)|(\[[^\]]+\])|(::?[\w-]+(?:\([^)]*\))?)")


def parse_compound(text: str) -> dict | None:
    """None = unsupported/irrelevant (pseudo-element, state pseudo-class, :is/:where)."""
    comp: dict[str, Any] = {"tag": None, "classes": [], "ids": [], "attrs": [], "pseudo": 0}
    pos = 0
    while pos < len(text):
        m = COMPOUND_RE.match(text, pos)
        if not m or m.end() == pos:
            return None
        tag, cls, ident, attr, pseudo = m.groups()
        if tag:
            comp["tag"] = tag.lower() if tag != "*" else None
        elif cls:
            comp["classes"].append(cls[1:])
        elif ident:
            comp["ids"].append(ident[1:])
        elif attr:
            am = ATTR_RE.fullmatch(attr[1:-1])
            if not am:
                return None
            comp["attrs"].append((am.group(1).lower(), am.group(2), am.group(3)))
        elif pseudo:
            if pseudo.startswith("::"):
                return None
            name = re.match(r":([\w-]+)", pseudo).group(1).lower()  # type: ignore[union-attr]
            if name in STATE_PSEUDO or name in ("is", "where", "has", "before", "after", "placeholder", "selection", "marker"):
                return None
            if name == "root":
                comp["tag"] = "html"
            comp["pseudo"] += 1
        pos = m.end()
    return comp


def parse_selector(sel: str) -> tuple[list[tuple[str, dict]], int] | None:
    sel = re.sub(r"\s*>\s*", " > ", sel.strip())
    if not sel or sel.startswith("@") or re.fullmatch(r"(from|to|[\d.]+%)(\s*,.*)?", sel) or "+" in sel or "~" in sel:
        return None
    tokens = sel.split()
    parts: list[tuple[str, dict]] = []
    comb = " "
    for tok in tokens:
        if tok == ">":
            comb = ">"
            continue
        comp = parse_compound(tok)
        if comp is None:
            return None
        parts.append((comb, comp))
        comb = " "
    if not parts:
        return None
    spec = sum(len(c["ids"]) * 100 + (len(c["classes"]) + len(c["attrs"]) + c["pseudo"]) * 10 + (1 if c["tag"] else 0)
               for _, c in parts)
    return parts, spec


class El:
    def __init__(self, tag: str, attrs: dict[str, str], parent: El | None) -> None:
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[El] = []
        self.text = ""
        self.classes = set((attrs.get("class") or "").split())
        self.style: dict[str, Any] = {}

    def desc(self) -> str:
        s = self.tag
        if self.attrs.get("id"):
            s += "#" + self.attrs["id"]
        if self.classes:
            s += "." + ".".join(sorted(self.classes))
        sec = self.parent
        while sec is not None and sec.tag not in ("section", "header", "footer", "nav", "main"):
            sec = sec.parent
        if sec is not None and sec is not self:
            s = f"{sec.tag}{('#' + sec.attrs['id']) if sec.attrs.get('id') else ''} {s}"
        return s

    def all_text(self) -> str:
        return self.text + "".join(c.all_text() for c in self.children if c.tag not in ("script", "style"))


def comp_matches(el: El, comp: dict) -> bool:
    if comp["tag"] and el.tag != comp["tag"]:
        return False
    if any(c not in el.classes for c in comp["classes"]):
        return False
    if any(el.attrs.get("id") != i for i in comp["ids"]):
        return False
    for name, op, val in comp["attrs"]:
        if name not in el.attrs:
            return False
        actual = el.attrs.get(name) or ""
        if op == "=" and actual != val:
            return False
        if op == "~=" and val not in actual.split():
            return False
        if op == "^=" and not actual.startswith(val or ""):
            return False
        if op == "$=" and not actual.endswith(val or ""):
            return False
        if op == "*=" and (val or "") not in actual:
            return False
    return True


def matches(el: El, parts: list[tuple[str, dict]]) -> bool:
    comb, comp = parts[-1]
    if not comp_matches(el, comp):
        return False
    rest = parts[:-1]
    if not rest:
        return True
    anc = el.parent
    if comb == ">":
        return anc is not None and matches(anc, rest)
    while anc is not None:
        if matches(anc, rest):
            return True
        anc = anc.parent
    return False


class DomBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = El("#document", {}, None)
        self.cur = self.root
        self.order: list[El] = []
        self.css_chunks: list[tuple[str, str]] = []  # (kind, href-or-css)
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        el = El(tag, a, self.cur)
        self.cur.children.append(el)
        self.order.append(el)
        if tag == "link" and "stylesheet" in (a.get("rel") or "").lower().split():
            self.css_chunks.append(("link", a.get("href") or ""))
        if tag == "style":
            self._in_style = True
            self.css_chunks.append(("style", ""))
        if tag not in VOID:
            self.cur = el

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID and self.cur.tag == tag.lower():
            self.cur = self.cur.parent or self.root

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "style":
            self._in_style = False
        node: El | None = self.cur
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.cur = node.parent

    def handle_data(self, data: str) -> None:
        if self._in_style and self.css_chunks:
            kind, css = self.css_chunks[-1]
            self.css_chunks[-1] = (kind, css + data)
            return
        self.cur.text += data


# ---------------------------------------------------------------------------
# per-variant validation
# ---------------------------------------------------------------------------

def px_size(value: str, parent_px: float, root_px: float) -> float:
    v = value.strip().lower()
    m = re.match(r"clamp\(\s*([^,]+),", v)
    if m:
        v = m.group(1).strip()
    m = re.fullmatch(r"([\d.]+)(px|rem|em|%|pt)?", v)
    if not m:
        return parent_px
    n, unit = float(m.group(1)), m.group(2) or "px"
    return {"px": n, "rem": n * root_px, "em": n * parent_px, "%": n * parent_px / 100, "pt": n * 4 / 3}[unit]


def backdrop_of(value: str) -> list[tuple[float, float, float, float]] | None | str:
    """Solid → [colour]; gradient → its stops; 'image' when only a picture; None when none set."""
    v = value.strip().lower()
    if v in ("none", "transparent", "inherit", "initial", "unset"):
        return None
    cols = [c for c in (parse_color(x) for x in color_literals(value, True)) if c]
    if "gradient(" in v:
        return cols or "image"
    if "url(" in v and not cols:
        return "image"
    return cols[:1] or None


def validate_variant(vid: str, vdir: Path, allowed_colors: set, allowed_fonts: set) -> dict:
    violations: list[dict] = []
    warnings: list[str] = []

    def add(rule: str, severity: str, where: str, message: str) -> None:
        violations.append({"rule": rule, "severity": severity, "where": where, "message": message})

    page = vdir / "index.html"
    if not page.is_file():
        add("missing_page", "critical", str(page), "the variant has no index.html")
        return {"id": vid, "page": str(page), "violations": violations, "warnings": warnings}

    dom = DomBuilder()
    dom.feed(page.read_text(encoding="utf-8", errors="replace"))
    dom.close()

    # ---- gather CSS in document order --------------------------------------------------------
    rules: list[tuple[str, str, list[tuple[str, str]]]] = []  # (source, selector, decls)
    for kind, payload in dom.css_chunks:
        if kind == "style":
            rules += [("<style>", s, d) for s, d in parse_css(payload)]
            continue
        href = payload.strip()
        if not href:
            continue
        if re.match(r"^(https?:)?//", href, re.I):
            warnings.append(f"remote stylesheet not validated: {href}")
            continue
        css_path = (vdir / href.split("?")[0].split("#")[0]).resolve()
        if not css_path.is_file():
            add("missing_stylesheet", "critical", href, f"linked stylesheet not found: {css_path.name}")
            continue
        rules += [(css_path.name, s, d) for s, d in parse_css(css_path.read_text(encoding="utf-8", errors="replace"))]

    # ---- brand: colours and fonts in CSS ------------------------------------------------------
    def check_decls(source: str, selector: str, decls: list[tuple[str, str]]) -> None:
        if selector.lower().startswith("@font-face"):
            for prop, val in decls:
                if prop == "font-family":
                    for fam in font_families(prop, val):
                        if fam not in allowed_fonts:
                            add("font_not_in_tokens", "serious", f"{source}: @font-face", f"font '{fam}' is not a brand font, fallback or generic family")
            return
        for prop, val in decls:
            colorish = prop in COLOR_PROPS or prop.startswith("--")
            for lit in color_literals(val, colorish):
                if lit.lower() in COLOR_KEYWORDS_OK:
                    continue
                c = parse_color(lit)
                if c is None:
                    continue
                if not color_allowed(c, allowed_colors):
                    add("color_not_in_tokens", "serious", f"{source}: {selector} {{{prop}}}",
                        f"colour {lit}{'' if lit.lower() == hexs(c) else ' (' + hexs(c) + ')'} is not a brand token colour")
            if is_font_prop(prop):
                for fam in font_families(prop, val):
                    if fam not in allowed_fonts:
                        add("font_not_in_tokens", "serious", f"{source}: {selector} {{{prop}}}",
                            f"font '{fam}' is not a brand font, fallback or generic family")

    for source, selector, decls in rules:
        check_decls(source, selector, decls)
    for el in dom.order:
        if el.attrs.get("style"):
            check_decls("inline style", el.desc(), split_decls(el.attrs["style"]))
        for attr in ("fill", "stroke", "color", "bgcolor", "stop-color"):
            val = el.attrs.get(attr)
            if val and val.strip().lower() not in COLOR_KEYWORDS_OK and not val.startswith("url("):
                c = parse_color(val)
                if c and not color_allowed(c, allowed_colors):
                    add("color_not_in_tokens", "serious", f"{el.desc()} [{attr}]", f"colour {val} is not a brand token colour")

    # ---- cascade -----------------------------------------------------------------------------
    compiled = []
    for order, (source, selector, decls) in enumerate(rules):
        if selector.startswith("@"):
            continue
        for single in selector.split(","):
            parsed = parse_selector(single)
            if parsed:
                compiled.append((parsed[1], order, parsed[0], decls))
    compiled.sort(key=lambda r: (r[0], r[1]))

    root_px = 16.0
    seen_contrast: dict[tuple, dict] = {}

    def compute(el: El, inherited: dict) -> None:
        declared: dict[str, str] = {}
        for _spec, _order, parts, decls in compiled:
            if matches(el, parts):
                for prop, val in decls:
                    declared[prop] = val
        if el.attrs.get("style"):
            for prop, val in split_decls(el.attrs["style"]):
                declared[prop] = val
        props = dict(inherited["props"])
        props.update({k: v for k, v in declared.items() if k.startswith("--")})

        def get(prop: str) -> str | None:
            v = declared.get(prop)
            return resolve_vars(v, props).strip() if v is not None else None

        style = {"props": props}
        color_v = get("color")
        fg = parse_color(color_v) if color_v and color_v.lower() not in ("inherit", "currentcolor", "unset", "initial") else None
        style["fg"] = fg or inherited["fg"]
        bg_v = get("background-color") or get("background")
        own = backdrop_of(bg_v) if bg_v else None
        if own is None:
            style["backdrop"] = inherited["backdrop"]
        elif own == "image":
            style["backdrop"] = "image"
        else:
            under = inherited["backdrop"]
            base: RGB = (255.0, 255.0, 255.0)
            if isinstance(under, list) and under:
                base = under[0]
            style["backdrop"] = [blend(c, base) for c in own]  # type: ignore[union-attr]
        size_v = get("font-size")
        parent_px = inherited["px"]
        px = px_size(size_v, parent_px, root_px) if size_v else parent_px * HEADING_FACTOR.get(el.tag, 1.0)
        style["px"] = px
        weight_v = (get("font-weight") or "").lower()
        if weight_v:
            style["bold"] = weight_v in ("bold", "bolder") or (weight_v.isdigit() and int(weight_v) >= 700)
        else:
            style["bold"] = inherited["bold"] or el.tag in BOLD_TAGS
        el.style = style

        if el.tag not in SKIP_TEXT and el.text.strip():
            backdrop = style["backdrop"]
            large = px >= 24 or (style["bold"] and px >= 18.66)
            need = 3.0 if large else 4.5
            if backdrop == "image":
                warnings.append(f"contrast not verifiable (text over an image): {el.desc()}")
            else:
                stops = backdrop if isinstance(backdrop, list) and backdrop else [(255.0, 255.0, 255.0)]
                fgc = style["fg"]
                worst = None
                for stop in stops:
                    fg_rgb = blend(fgc, stop[:3])  # type: ignore[arg-type]
                    ratio = contrast(fg_rgb, stop[:3])  # type: ignore[arg-type]
                    if worst is None or ratio < worst[0]:
                        worst = (ratio, fg_rgb, stop[:3])
                if worst and worst[0] < need:
                    key = (hexs(worst[1]), hexs(worst[2]), need, el.tag, tuple(sorted(el.classes)))
                    if key in seen_contrast:
                        seen_contrast[key]["count"] += 1
                    else:
                        entry = {"rule": "contrast", "severity": "serious", "where": el.desc(),
                                 "message": f"text {hexs(worst[1])} on {hexs(worst[2])} is {worst[0]:.2f}:1, needs {need}:1"
                                            f" ({'large' if large else 'normal'} text, {px:.0f}px)", "count": 1}
                        seen_contrast[key] = entry
                        violations.append(entry)
        if el.tag not in ("script", "style", "template"):
            for child in el.children:
                compute(child, style)

    # Browser defaults: black text on a white canvas, 16px.
    base_style = {"props": {}, "fg": (0.0, 0.0, 0.0, 1.0), "backdrop": [(255.0, 255.0, 255.0, 1.0)], "px": root_px, "bold": False}
    for child in dom.root.children:
        compute(child, base_style)

    # ---- document structure and a11y ---------------------------------------------------------
    html = next((e for e in dom.order if e.tag == "html"), None)
    if html is None or not (html.attrs.get("lang") or "").strip():
        add("lang", "serious", "<html>", "the <html> element needs a non-empty lang attribute")
    title = next((e for e in dom.order if e.tag == "title"), None)
    if title is None or not title.all_text().strip():
        add("title", "moderate", "<head>", "the page needs a non-empty <title>")
    if not any(e.tag == "meta" and (e.attrs.get("name") or "").lower() == "viewport" for e in dom.order):
        add("viewport", "moderate", "<head>", 'add <meta name="viewport" content="width=device-width, initial-scale=1">')
    mains = [e for e in dom.order if e.tag == "main" or (e.attrs.get("role") or "").lower() == "main"]
    if len(mains) != 1:
        add("main_landmark", "serious", "<body>", f"exactly one <main> landmark expected, found {len(mains)}")
    headings = [e for e in dom.order if re.fullmatch(r"h[1-6]", e.tag)]
    h1s = [e for e in headings if e.tag == "h1"]
    if len(h1s) != 1:
        add("h1_count", "serious", "<body>", f"exactly one <h1> expected, found {len(h1s)}")
    prev = 0
    for h in headings:
        level = int(h.tag[1])
        if prev and level > prev + 1:
            add("heading_order", "moderate", h.desc(), f"<{h.tag}> follows <h{prev}> - a heading level is skipped")
        elif not prev and level != 1:
            add("heading_order", "moderate", h.desc(), f"the first heading is <{h.tag}>, expected <h1>")
        prev = level
    for img in (e for e in dom.order if e.tag == "img"):
        if "alt" not in img.attrs:
            add("img_alt", "critical", f"{img.desc()} src={img.attrs.get('src', '')!r}", "<img> has no alt attribute (use alt=\"\" only if decorative)")
    label_for = {e.attrs.get("for") for e in dom.order if e.tag == "label" and e.attrs.get("for")}

    def in_label(el: El) -> bool:
        p = el.parent
        while p is not None:
            if p.tag == "label":
                return True
            p = p.parent
        return False

    def named(el: El) -> bool:
        return any((el.attrs.get(a) or "").strip() for a in ("aria-label", "aria-labelledby", "title"))

    for ctl in (e for e in dom.order if e.tag in ("input", "select", "textarea")):
        typ = (ctl.attrs.get("type") or "text").lower()
        if typ in ("hidden", "submit", "button", "reset"):
            if typ != "hidden" and not ((ctl.attrs.get("value") or "").strip() or named(ctl)):
                add("accessible_name", "serious", ctl.desc(), f"<input type={typ}> needs a value or aria-label")
            continue
        if typ == "image":
            if not (ctl.attrs.get("alt") or "").strip():
                add("img_alt", "critical", ctl.desc(), "<input type=image> needs alt text")
            continue
        if not ((ctl.attrs.get("id") and ctl.attrs["id"] in label_for) or in_label(ctl) or named(ctl)):
            add("form_label", "critical", ctl.desc(), f"<{ctl.tag}> has no associated <label> (for/id), wrapping label, or aria-label")

    def has_name(el: El) -> bool:
        if named(el) or el.all_text().strip():
            return True
        stack = list(el.children)
        while stack:
            c = stack.pop()
            if c.tag == "img" and (c.attrs.get("alt") or "").strip():
                return True
            if c.tag == "svg" and (named(c) or any(k.tag == "title" for k in c.children)):
                return True
            stack.extend(c.children)
        return False

    for el in (e for e in dom.order if e.tag in ("button", "a")):
        if el.tag == "a" and "href" not in el.attrs:
            continue
        if (el.attrs.get("aria-hidden") or "").lower() == "true":
            continue
        if not has_name(el):
            add("accessible_name", "serious", el.desc(), f"<{el.tag}> has no text or aria-label")

    return {"id": vid, "page": str(page), "violations": violations, "warnings": warnings}


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def variant_ids(ctx: dict, run_dir: Path) -> list[str]:
    list_path = (ctx.get("artifacts") or {}).get("design_variant_list") or str(run_dir / LIST_REL)
    try:
        data = json.loads(Path(list_path).read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) else data
        ids = [str(i.get("id")) for i in items or [] if isinstance(i, dict) and i.get("id")]
        if ids:
            return ids
    except (OSError, ValueError, AttributeError):
        pass
    vroot = run_dir / VARIANTS_REL
    return sorted(p.name for p in vroot.iterdir() if p.is_dir()) if vroot.is_dir() else []


def write_report(run_dir: Path, report: dict) -> tuple[Path, Path]:
    jpath, mpath = run_dir / REPORT_JSON_REL, run_dir / REPORT_MD_REL
    jpath.parent.mkdir(parents=True, exist_ok=True)
    jpath.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [f"# Design validation{' - round ' + str(report['round']) if report.get('round') else ''}", "",
             f"Total violations: **{report['total_violations']}**", ""]
    if report.get("token_warnings"):
        lines += ["## Brand token warnings", ""] + [f"- {w}" for w in report["token_warnings"]] + [""]
    for v in report["variants"]:
        lines += [f"## {v['id']} - {v['violation_count']} violation(s)", "", f"Page: `{v['page']}`", ""]
        if v["violations"]:
            lines += ["| Rule | Severity | Where | Message |", "|---|---|---|---|"]
            for x in v["violations"][:MAX_LISTED]:
                cnt = f" (x{x['count']})" if x.get("count", 1) > 1 else ""
                lines.append(f"| {x['rule']} | {x['severity']} | `{x['where']}` | {x['message']}{cnt} |".replace("\n", " "))
            if len(v["violations"]) > MAX_LISTED:
                lines.append(f"\n... {len(v['violations']) - MAX_LISTED} more in validation.json")
            lines.append("")
        else:
            lines += ["No violations.", ""]
        if v["warnings"]:
            lines += ["Warnings (not counted):", ""] + [f"- {w}" for w in sorted(set(v["warnings"]))[:50]] + [""]
    lines += ["## Not evaluated", "",
              "State pseudo-classes (:hover, :focus), pseudo-elements, sibling combinators and :is()/:where() are not "
              "evaluated for contrast; text over images is a warning. Check those by eye.", ""]
    mpath.write_text("\n".join(lines), encoding="utf-8")
    return jpath, mpath


def main() -> None:
    raw = os.environ.get("SWARM_GATE_CONTEXT")
    if not raw:
        verdict(False, "SWARM_GATE_CONTEXT is not set - this script is run by the swarm engine")
    ctx = json.loads(raw)
    run_dir = Path(ctx["run_dir"])
    tokens_path = Path((ctx.get("artifacts") or {}).get("design_brand_tokens") or run_dir / TOKENS_REL)
    tokens, token_problems, token_warnings = load_tokens(tokens_path)

    if "--tokens-only" in sys.argv[1:]:
        if token_problems:
            verdict(False, "brand tokens unusable: " + "; ".join(token_problems),
                    detail={"problems": token_problems, "warnings": token_warnings})
        colors, fonts = allowed_sets(tokens)
        verdict(True, f"brand tokens usable: {len(colors)} colour(s), {len(fonts - GENERIC_FONTS)} font name(s)"
                + (f"; {len(token_warnings)} warning(s)" if token_warnings else ""),
                detail={"warnings": token_warnings})

    if token_problems:
        verdict(False, "brand tokens unusable: " + "; ".join(token_problems),
                detail={"problems": token_problems}, vars={"design_violations": len(token_problems)})

    allowed_colors, allowed_fonts = allowed_sets(tokens)
    ids = variant_ids(ctx, run_dir)
    if not ids:
        verdict(False, "no variants to validate", vars={"design_violations": 1})

    results = []
    for vid in ids:
        res = validate_variant(vid, run_dir / VARIANTS_REL / vid, allowed_colors, allowed_fonts)
        res["violation_count"] = sum(int(v.get("count", 1)) for v in res["violations"])
        results.append(res)
    total = sum(r["violation_count"] for r in results)
    by_variant = {r["id"]: r["violation_count"] for r in results}
    by_rule: dict[str, int] = {}
    for r in results:
        for v in r["violations"]:
            by_rule[v["rule"]] = by_rule.get(v["rule"], 0) + int(v.get("count", 1))
    report = {"round": ctx.get("round"), "passed": total == 0, "total_violations": total,
              "by_variant": by_variant, "by_rule": by_rule, "token_warnings": token_warnings, "variants": results}
    jpath, mpath = write_report(run_dir, report)
    summary = ", ".join(f"{k}: {v}" for k, v in by_variant.items())
    verdict(total == 0, f"{total} violation(s) - {summary}" + (f" - by rule {by_rule}" if by_rule else ""),
            detail={"by_variant": by_variant, "by_rule": by_rule},
            artifacts={"design_validation": str(jpath), "design_validation_report": str(mpath)},
            vars={"design_violations": total, "design_violations_by_variant": by_variant,
                  "design_validation_round": ctx.get("round")})


if __name__ == "__main__":
    main()
