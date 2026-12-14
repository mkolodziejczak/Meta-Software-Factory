"""Architecture Decision Records: parse, check, create and change them (module extra-adr).

Stdlib only: the gate ``adr_check.py`` and the module's engine (API and ``factory adr``) both use it.

An ADR is ``NNNN-title-in-kebab-case.md`` in the ADR folder (``docs/adr`` of the workspace, or the
factory's ``knowledge/adr``), in one of two templates:

- **nygard**: ``# N. Title``, ``Date: YYYY-MM-DD``, sections Status, Context, Decision,
  Consequences, Alternatives considered, Links.
- **madr**: front matter ``status:`` and ``date:``, ``# Title``, sections Context and Problem
  Statement, Considered Options, Decision Outcome (with ``### Consequences``), More Information.

Links between ADRs are lines ``Supersedes [N. Title](NNNN-title.md)`` and
``Superseded by [N. Title](NNNN-title.md)`` (in Status for nygard, in More Information for madr).
Once an ADR is Accepted only its status and those links may change: a changed decision is a new
ADR that supersedes the old one.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

STATUSES = ("Proposed", "Accepted", "Rejected", "Deprecated", "Superseded")
FROZEN = ("Accepted", "Superseded", "Deprecated")  # the text of these may no longer change
FILE_RE = re.compile(r"^(\d{4})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
NOT_ADRS = {"readme.md", "index.md", "template.md", "adr-template.md", "decision-record-template.md"}
LINK_RE = re.compile(r"^\s*[-*]?\s*(Supersedes|Superseded by|Amends|Amended by|Relates to)\s*:?\s*\[([^\]]*)\]\(([^)\s]+)\)", re.I | re.M)
INDEX_START, INDEX_END = "<!-- adr-index:start -->", "<!-- adr-index:end -->"

NYGARD_SECTIONS = ["Status", "Context", "Decision", "Consequences"]
NYGARD_NEW = ["Alternatives considered", "Links"]
MADR_SECTIONS = ["Context and Problem Statement", "Decision Outcome"]
MADR_NEW = ["Considered Options", "Consequences"]

TEMPLATES = {
    "nygard": """# NNNN. TITLE

Date: YYYY-MM-DD

## Status

Proposed

## Context

What is the issue that motivates this decision? The forces at play (technical, product, team,
cost), stated as facts. Link the plan, spec or issue it came from.

## Decision

What we will do, in full sentences and active voice: "We will ...".

## Consequences

What becomes easier and what becomes harder because of this decision: risks, costs, follow-up work.

## Alternatives considered

- **An option**: what it is, and why it was not chosen.

## Links

- The plan, spec or issue this decision came from.
""",
    "madr": """---
status: proposed
date: YYYY-MM-DD
---

# TITLE

## Context and Problem Statement

What is the problem, and why does it need a decision now? Two or three sentences, with a link to
the plan, spec or issue it came from.

## Considered Options

- An option
- Another option

## Decision Outcome

Chosen option: "An option", because it is the only one that meets the drivers above.

### Consequences

- Good, because ...
- Bad, because ...

## More Information

- The plan, spec or issue this decision came from.
""",
}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def _front_matter(text: str) -> tuple[dict[str, str], str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, re.S)
    if not m:
        return {}, text
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip().lower()] = v.strip().strip("'\"")
    return fm, text[m.end():]


def sections(body: str) -> dict[str, str]:
    """{heading (as written): content} for every ## and ### heading."""
    out: dict[str, str] = {}
    parts = re.split(r"(?m)^(#{2,3})\s+(.+?)\s*$", body)
    for i in range(1, len(parts) - 1, 3):
        out[parts[i + 1].strip()] = parts[i + 2].strip("\n")
    return out


def _section(secs: dict[str, str], name: str) -> str | None:
    for k, v in secs.items():
        if k.strip().lower() == name.lower():
            return v
    return None


def norm_status(raw: str | None) -> str | None:
    if not raw:
        return None
    word = re.split(r"[\s,.(]", raw.strip(), maxsplit=1)[0].strip("*_").capitalize()
    return word if word in STATUSES else None


def link_number(target: str) -> int | None:
    m = re.match(r"(?:.*/)?(\d{4})-[^/]*\.md$", target.strip())
    return int(m.group(1)) if m else None


def guess_template(text: str) -> str:
    return "madr" if text.lstrip().startswith("---") else "nygard"


def parse(path: Path, text: str | None = None) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace") if text is None else text
    m = FILE_RE.match(path.name)
    number = int(m.group(1)) if m else None
    fm, body = _front_matter(text)
    tpl = "madr" if fm else "nygard"
    h1 = re.search(r"(?m)^#\s+(.+?)\s*$", body)
    title_line = h1.group(1).strip() if h1 else ""
    tm = re.match(r"^(\d+)\.\s*(.+)$", title_line)
    title_number = int(tm.group(1)) if tm else None
    title = (tm.group(2) if tm else title_line).strip()
    secs = sections(body)
    if tpl == "madr":
        status_raw = fm.get("status", "")
        adr_date = fm.get("date") or None
    else:
        st_sec = _section(secs, "Status") or ""
        status_raw = next((ln.strip() for ln in st_sec.splitlines() if ln.strip() and not LINK_RE.match(ln)), "")
        dm = re.search(r"(?m)^\s*Date:\s*(\S+)", body)
        adr_date = dm.group(1) if dm else None
    links = []
    for lm in LINK_RE.finditer(text):
        links.append({"kind": lm.group(1).lower(), "text": lm.group(2), "target": lm.group(3), "number": link_number(lm.group(3))})
    # MADR status "superseded by ADR-0005" names its successor in the status itself.
    by = re.search(r"superseded by\s+(?:adr[- ]?)?(\d+)", status_raw, re.I)
    superseded_by = sorted({lk["number"] for lk in links if lk["kind"] == "superseded by" and lk["number"] is not None}
                           | ({int(by.group(1))} if by else set()))
    return {
        "number": number, "file": path.name, "path": str(path), "title": title, "title_number": title_number,
        "status": norm_status(status_raw), "status_raw": status_raw, "date": adr_date, "template": tpl,
        "supersedes": sorted({lk["number"] for lk in links if lk["kind"] == "supersedes" and lk["number"] is not None}),
        "superseded_by": superseded_by, "links": links, "sections": list(secs.keys()),
    }


def adr_files(folder: Path) -> tuple[list[Path], list[Path]]:
    """(ADR files, other markdown files that look like misnamed ADRs)."""
    if not folder.is_dir():
        return [], []
    adrs, odd = [], []
    for p in sorted(folder.glob("*.md")):
        if FILE_RE.match(p.name):
            adrs.append(p)
        elif p.name.lower() not in NOT_ADRS:
            odd.append(p)
    return adrs, odd


def list_adrs(folder: Path) -> list[dict[str, Any]]:
    return [parse(p) for p in adr_files(folder)[0]]


def find(folder: Path, number: int) -> Path | None:
    for p in adr_files(folder)[0]:
        if int(FILE_RE.match(p.name).group(1)) == number:  # type: ignore[union-attr]
            return p
    return None


# ---------------------------------------------------------------------------
# The frozen part of an ADR: everything but its status, date and links
# ---------------------------------------------------------------------------

def frozen_text(text: str) -> str:
    fm, body = _front_matter(text)
    keep = []
    skip = False
    for line in body.splitlines():
        h = re.match(r"^(#{2,3})\s+(.+?)\s*$", line)
        if h:
            name = h.group(2).strip().lower()
            skip = name in ("status", "links")
            if skip:
                continue
        if skip or LINK_RE.match(line) or re.match(r"^\s*Date:\s*\S+", line):
            continue
        keep.append(line.rstrip())
    return re.sub(r"\n{2,}", "\n\n", "\n".join(keep)).strip()


def frozen_hash(text: str) -> str:
    return hashlib.sha256(frozen_text(text).encode("utf-8")).hexdigest()


def git_head_text(path: Path) -> str | None:
    """The file as committed at HEAD (None when not in git or not tracked)."""
    try:
        top = subprocess.run(["git", "-C", str(path.parent), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=20, check=False)
        if top.returncode != 0:
            return None
        rel = path.resolve().relative_to(Path(top.stdout.strip()).resolve()).as_posix()
        show = subprocess.run(["git", "-C", top.stdout.strip(), "show", f"HEAD:{rel}"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=20, check=False)
        return show.stdout if show.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------

# Sentences of the templates that must not survive into a written record.
PLACEHOLDERS = (
    "What is the issue that motivates this decision?",
    'What we will do, in full sentences and active voice: "We will ...".',
    "What becomes easier and what becomes harder because of this decision: risks, costs, follow-up work.",
    "**An option**: what it is, and why it was not chosen.",
    "What is the problem, and why does it need a decision now?",
    'Chosen option: "An option", because it is the only one that meets the drivers above.',
)


def placeholders_left(text: str) -> list[str]:
    return [p for p in PLACEHOLDERS if p in text]


def check(folder: Path, template: str, snapshot: dict[str, Any] | None = None, *, use_git: bool = True) -> tuple[list[str], list[dict[str, Any]]]:
    """Problems with the ADR folder (empty = fine) and the parsed ADRs.

    snapshot: {file: {"hash": frozen hash, "status": status}} of the ADRs as last accepted by
    this check; with git, the committed version counts as a baseline too."""
    problems: list[str] = []
    files, odd = adr_files(folder)
    for p in odd:
        problems.append(f"{p.name}: not named like an ADR (NNNN-title-in-kebab-case.md)")
    adrs = [parse(p) for p in files]
    by_num: dict[int, list[dict[str, Any]]] = {}
    for a in adrs:
        by_num.setdefault(a["number"], []).append(a)
    for n, same in sorted(by_num.items()):
        if len(same) > 1:
            problems.append(f"ADR number {n:04d} is used by {len(same)} files: {', '.join(a['file'] for a in same)}")
    nums = sorted(by_num)
    if nums:
        first = nums[0]
        if first not in (0, 1):
            problems.append(f"numbering starts at {first:04d}; it starts at 0001 (or 0000)")
        missing = [n for n in range(first, nums[-1] + 1) if n not in by_num]
        if missing:
            problems.append("numbering has gaps: " + ", ".join(f"{n:04d}" for n in missing) + " (numbers are never reused or skipped)")
    snapshot = snapshot or {}
    for a in adrs:
        p = Path(a["path"])
        text = p.read_text(encoding="utf-8", errors="replace")
        name = a["file"]
        if a["template"] != template:
            problems.append(f"{name}: written in the {a['template']} format; this project uses {template} (template: knowledge/decision-record-template.md)")
        if not a["title"]:
            problems.append(f"{name}: no title (a level-1 heading)")
        if template == "nygard" and a["template"] == "nygard":
            if a["title_number"] is None:
                problems.append(f"{name}: the title must start with its number: '# {a['number']}. {a['title'] or 'Title'}'")
            elif a["title_number"] != a["number"]:
                problems.append(f"{name}: the title says {a['title_number']}, the file name {a['number']}")
        if not a["status_raw"]:
            problems.append(f"{name}: no status")
        elif a["status"] is None:
            problems.append(f"{name}: status {a['status_raw']!r} is not one of {', '.join(STATUSES)}")
        if a["date"] and not re.match(r"^\d{4}-\d{2}-\d{2}$", a["date"]):
            problems.append(f"{name}: date {a['date']!r} is not YYYY-MM-DD")
        elif not a["date"]:
            problems.append(f"{name}: no date ({'front matter date:' if template == 'madr' else 'a line Date: YYYY-MM-DD'})")
        left = placeholders_left(text)
        if left:
            problems.append(f"{name}: still has the template's placeholder text ({left[0][:48]}...); write the record's own content")
        committed = git_head_text(p) if use_git else None
        is_new = committed is None and name not in snapshot
        required = (NYGARD_SECTIONS + (NYGARD_NEW if is_new else [])) if a["template"] == "nygard" else (MADR_SECTIONS + (MADR_NEW if is_new else []))
        have = {s.lower() for s in a["sections"]}
        missing = [s for s in required if s.lower() not in have]
        if missing:
            problems.append(f"{name}: missing section(s) {', '.join(missing)}")
        for lk in a["links"]:
            if lk["number"] is None or lk["number"] not in by_num:
                problems.append(f"{name}: link '{lk['kind']} {lk['target']}' does not point to an ADR in this folder")
        if a["status"] == "Superseded" and not a["superseded_by"]:
            problems.append(f"{name}: Superseded, but it does not say by which ADR (a line 'Superseded by [N. Title](NNNN-title.md)')")
        for n in a["superseded_by"]:
            if n not in by_num:
                problems.append(f"{name}: superseded by {n:04d}, which does not exist")
        if a["status"] == "Accepted":
            for n in a["supersedes"]:
                old = by_num.get(n, [None])[0]
                if old is not None and old["status"] != "Superseded":
                    problems.append(f"{name} supersedes {old['file']}, which is still {old['status'] or 'without a status'}: mark it Superseded with a link back")
        # History is never rewritten: an accepted ADR keeps its text.
        baselines = []
        if name in snapshot:
            baselines.append(("as last accepted", snapshot[name].get("status"), snapshot[name].get("hash")))
        if committed is not None:
            cp = parse(p, committed)
            baselines.append(("as committed", cp["status"], frozen_hash(committed)))
        for label, old_status, old_hash in baselines:
            if old_status in FROZEN:
                if old_hash and old_hash != frozen_hash(text):
                    problems.append(f"{name} was {old_status} ({label}); only its status and links may change. "
                                    "Write a new ADR that supersedes it instead, and restore its text")
                    break
                if a["status"] not in FROZEN:
                    problems.append(f"{name} was {old_status} ({label}) and is now {a['status'] or 'without a status'}; an accepted decision is superseded or deprecated, never reopened")
                    break
    for f, s in snapshot.items():
        if s.get("status") in FROZEN and not (folder / f).is_file():
            problems.append(f"{f} was {s['status']} and has been deleted; decisions are never deleted, only superseded")
    return problems, adrs


def make_snapshot(folder: Path) -> dict[str, Any]:
    out = {}
    for p in adr_files(folder)[0]:
        a = parse(p)
        if a["status"] in FROZEN:
            out[p.name] = {"status": a["status"], "hash": frozen_hash(p.read_text(encoding="utf-8", errors="replace"))}
    return out


# ---------------------------------------------------------------------------
# Creating and changing
# ---------------------------------------------------------------------------

def slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return s[:60].rstrip("-") or "decision"


def next_number(folder: Path) -> int:
    nums = [int(FILE_RE.match(p.name).group(1)) for p in adr_files(folder)[0]]  # type: ignore[union-attr]
    return (max(nums) + 1) if nums else 1


def template_text(template: str, template_file: Path | None = None) -> str:
    if template_file is not None and template_file.is_file():
        t = template_file.read_text(encoding="utf-8")
        if "TITLE" in t:
            return t
    return TEMPLATES.get(template, TEMPLATES["nygard"])


def new_adr(folder: Path, title: str, template: str, template_file: Path | None = None, today: str | None = None) -> Path:
    title = " ".join(title.split()).strip()
    if not title:
        raise ValueError("an ADR needs a title")
    folder.mkdir(parents=True, exist_ok=True)
    n = next_number(folder)
    text = template_text(template, template_file)
    text = text.replace("NNNN", str(n)).replace("TITLE", title).replace("YYYY-MM-DD", today or date.today().isoformat())
    path = folder / f"{n:04d}-{slugify(title)}.md"
    path.write_text(text, encoding="utf-8")
    return path


def _link_line(kind: str, target: dict[str, Any]) -> str:
    return f"{kind} [{target['number']}. {target['title']}]({target['file']})"


def set_status(path: Path, status: str, *, add_links: list[str] | None = None, today: str | None = None) -> str:
    """Rewrite an ADR's status (and append link lines); nothing else in the file changes."""
    status = status.capitalize()
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    text = path.read_text(encoding="utf-8", errors="replace")
    links = [ln for ln in add_links or [] if ln not in text]
    if text.lstrip().startswith("---"):
        word = status.lower()
        if status == "Superseded":
            by = [ln for ln in links if ln.lower().startswith("superseded by")]
            n = link_number(re.search(r"\(([^)]+)\)", by[0]).group(1)) if by else None  # type: ignore[union-attr]
            word = f"superseded by ADR-{n:04d}" if n is not None else "superseded"
        text = re.sub(r"(?m)^(status:\s*).*$", lambda m: m.group(1) + word, text, count=1)
        if links:
            if re.search(r"(?m)^## More Information\s*$", text):
                text = re.sub(r"(?m)^(## More Information[ \t]*\r?\n)", lambda m: m.group(1) + "\n" + "\n".join(f"- {ln}" for ln in links) + "\n", text, count=1)
            else:
                text = text.rstrip() + "\n\n## More Information\n\n" + "\n".join(f"- {ln}" for ln in links) + "\n"
    else:
        m = re.search(r"(?m)^## Status[ \t]*\r?\n", text)
        if not m:
            raise ValueError(f"{path.name} has no '## Status' section")
        start = m.end()
        nxt = re.search(r"(?m)^## ", text[start:])
        end = start + nxt.start() if nxt else len(text)
        old_links = [ln.strip() for ln in text[start:end].splitlines() if LINK_RE.match(ln)]
        block = "\n" + "\n\n".join([status, *old_links, *links]) + "\n"
        rest = text[end:].lstrip("\n")
        text = text[:start] + block + ("\n" + rest if rest else "")
    path.write_text(text, encoding="utf-8")
    return text


def supersede(folder: Path, old: int, new: int) -> tuple[Path, Path]:
    po, pn = find(folder, old), find(folder, new)
    if po is None or pn is None:
        raise ValueError(f"no ADR {(old if po is None else new):04d} in {folder}")
    if new <= old:
        raise ValueError(f"a decision is superseded by a newer record: write it first (it gets a number above {old:04d})")
    ao, an = parse(po), parse(pn)
    set_status(po, "Superseded", add_links=[_link_line("Superseded by", an)])
    # The new ADR names what it replaces; its own status stays as it is.
    set_status(pn, an["status"] or "Proposed", add_links=[_link_line("Supersedes", ao)])
    return po, pn


# ---------------------------------------------------------------------------
# The index (README.md of the ADR folder)
# ---------------------------------------------------------------------------

def index_table(adrs: list[dict[str, Any]]) -> str:
    rows = ["| ADR | Title | Status | Date |", "|---|---|---|---|"]
    for a in sorted(adrs, key=lambda a: a["number"] or 0):
        st = a["status"] or a["status_raw"] or "?"
        if a["superseded_by"]:
            st += " by " + ", ".join(f"{n:04d}" for n in a["superseded_by"])
        rows.append(f"| [{a['number']:04d}]({a['file']}) | {a['title']} | {st} | {a['date'] or ''} |")
    return "\n".join(rows)


def update_index(folder: Path, *, create: bool = True) -> bool:
    """Refresh the table between the index markers of README.md; create the README when there is
    none. A README without the markers belongs to the project and is left alone."""
    readme = folder / "README.md"
    block = f"{INDEX_START}\n{index_table(list_adrs(folder))}\n{INDEX_END}"
    if readme.is_file():
        text = readme.read_text(encoding="utf-8", errors="replace")
        if INDEX_START not in text or INDEX_END not in text:
            return False
        new = re.sub(re.escape(INDEX_START) + r".*?" + re.escape(INDEX_END), lambda _m: block, text, flags=re.S)
        if new != text:
            readme.write_text(new, encoding="utf-8")
            return True
        return False
    if not create:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    readme.write_text("# Architecture decision records\n\nThe significant decisions about this system, one record each, never rewritten: a changed\n"
                      "decision is a new record that supersedes the old one.\n\n" + block + "\n", encoding="utf-8")
    return True
