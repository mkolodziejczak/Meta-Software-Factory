"""One coding agent for the whole studio: teams, roles and agents that name none use it."""

from __future__ import annotations

import pytest

from swarm import coding_agent
from swarm.providers.base import AgentRequest
from swarm.providers.claude import ClaudeProvider
from swarm.spec import Defaults


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv(coding_agent.ENV_PROVIDER, raising=False)
    monkeypatch.delenv(coding_agent.ENV_MODEL, raising=False)


def test_without_a_setting_it_is_picked_from_what_is_installed(monkeypatch):
    for found, want in ((["codex"], "codex"), (["pi", "claude", "codex"], "claude"), (["copilot", "pi"], "copilot"), ([], "claude")):
        monkeypatch.setattr(coding_agent, "installed", lambda refresh=False, f=found: list(f))
        assert coding_agent.studio_default() == (want, "")  # the model: that CLI's own default


def test_the_setting_wins_and_brings_its_model(monkeypatch):
    monkeypatch.setattr(coding_agent, "installed", lambda refresh=False: ["claude"])
    monkeypatch.setenv(coding_agent.ENV_PROVIDER, "codex")
    monkeypatch.setenv(coding_agent.ENV_MODEL, "gpt-6-luna")
    assert coding_agent.studio_default() == ("codex", "gpt-6-luna")


def test_a_spec_that_names_its_coding_agent_keeps_it(monkeypatch):
    from swarm.org import Role, TeamSpec, compose

    monkeypatch.setenv(coding_agent.ENV_PROVIDER, "codex")
    monkeypatch.setenv(coding_agent.ENV_MODEL, "gpt-6-luna")
    inherits = compose(TeamSpec(id="t", name="T", roles=[Role(id="lead", label="Lead", reports_to=None)]), None)
    assert inherits.defaults.provider == "" and inherits.defaults.model == ""  # nothing written into the team
    resolved = coding_agent.resolve(inherits)
    assert (resolved.defaults.provider, resolved.defaults.model) == ("codex", "gpt-6-luna")
    own = compose(TeamSpec(id="t", name="T", defaults=Defaults(provider="pi"), roles=[Role(id="lead", label="Lead", reports_to=None)]), None)
    assert coding_agent.resolve(own).defaults.provider == "pi" and coding_agent.resolve(own).defaults.model == ""  # never codex's model on pi


def test_a_standing_agent_inherits_too(monkeypatch):
    from swarm.agents_lib import SharedAgent
    from swarm.org import agent_team

    monkeypatch.setenv(coding_agent.ENV_PROVIDER, "copilot")
    team = agent_team(SharedAgent(id="helper", home="~/x", instructions="i"))
    assert team.defaults.provider == ""
    from swarm.org import compose

    assert coding_agent.resolve(compose(team, None)).defaults.provider == "copilot"


def test_no_model_means_the_clis_own_default(tmp_path):
    r = AgentRequest(prompt="x", model="", working_dir=str(tmp_path), output_file=str(tmp_path / "a.jsonl"))
    assert "--model" not in ClaudeProvider().argv(r, None)


def test_the_studio_setting_reaches_the_engine(server, monkeypatch):
    s = server.get_settings()
    assert s["coding_agent"]["provider"] and s["coding_agent"]["chosen"] is False
    body = {**{k: v for k, v in s.items() if k in server.settings_mod.Settings.model_fields}, "default_provider": "pi", "default_model": "openai/gpt-6-luna"}
    out = server.put_settings(body)
    assert out["coding_agent"] == {**out["coding_agent"], "provider": "pi", "model": "openai/gpt-6-luna", "chosen": True}
    import os

    assert os.environ[coding_agent.ENV_PROVIDER] == "pi"
    server.put_settings({**body, "default_provider": "", "default_model": ""})
    assert coding_agent.ENV_PROVIDER not in os.environ
