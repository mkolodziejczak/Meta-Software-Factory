"""The studio's coding agent: one CLI (and model) for everything that does not name its own.

Teams, roles and standing agents leave ``provider`` empty to use it, and a model left empty
means the CLI's own default model. It is resolved when a run starts and never written back
into a team's or agent's file, so the files stay portable between people who use different
coding agents.

The choice is the studio setting (Settings → Coding agent), passed to the engine as
``SWARM_DEFAULT_PROVIDER`` / ``SWARM_DEFAULT_MODEL``. Unset, it is picked from what is
installed: the only supported CLI there is, else Claude Code if present, else the first one
found, else Claude Code.
"""

from __future__ import annotations

import os
import threading

ENV_PROVIDER = "SWARM_DEFAULT_PROVIDER"
ENV_MODEL = "SWARM_DEFAULT_MODEL"
PREFERRED = ("claude", "codex", "copilot", "pi")

_installed: list[str] | None = None
_lock = threading.Lock()


def installed(refresh: bool = False) -> list[str]:
    """The supported CLIs that answer ``--version`` on this machine (cached)."""
    global _installed  # noqa: PLW0603
    with _lock:
        if _installed is None or refresh:
            from swarm.providers import BUILTIN  # noqa: PLC0415

            found = []
            for pid in PREFERRED:
                cls = BUILTIN.get(pid)
                try:
                    if cls is not None and cls().check_installed() is None:
                        found.append(pid)
                except Exception:  # noqa: BLE001
                    continue
            _installed = found
        return list(_installed)


def detected() -> str:
    """The CLI picked when the studio has no setting."""
    found = installed()
    if len(found) == 1:
        return found[0]
    if "claude" in found:
        return "claude"
    return found[0] if found else "claude"


def studio_default() -> tuple[str, str]:
    """(provider, model) for whatever does not name its own; model "" = the CLI's default."""
    provider = os.environ.get(ENV_PROVIDER, "").strip() or detected()
    model = os.environ.get(ENV_MODEL, "").strip() if os.environ.get(ENV_PROVIDER, "").strip() else ""
    return provider, model


def resolve(spec):  # type: ignore[no-untyped-def]
    """A copy of a run's spec with the studio's coding agent where it names none."""
    d = spec.defaults
    if d.provider:
        return spec
    provider, model = studio_default()
    return spec.model_copy(deep=True, update={"defaults": d.model_copy(update={"provider": provider, "model": d.model or model})})
