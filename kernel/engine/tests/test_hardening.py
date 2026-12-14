"""Read-only sessions, state saves on Windows, and the `swarm msg` board commands."""

from __future__ import annotations

from pathlib import Path

from swarm.providers.base import AgentRequest
from swarm.providers.claude import ClaudeProvider, _rule_path
from swarm.state import RunState


def _argv(**kw) -> list[str]:
    req = AgentRequest(prompt="p", model="m", working_dir="w", output_file="o", **kw)
    return ClaudeProvider().argv(req, None)


def test_default_permissions_are_explicit_and_writes_confined(tmp_path):
    run_dir = tmp_path / "runs" / "R1"
    argv = _argv(permission_mode="default", allowed_tools=["Read", "Write", "Edit", "Bash(swarm:*)"], writable_dirs=[str(run_dir)])
    # never left to the CLI's own default (`auto` approves anything)
    assert argv[argv.index("--permission-mode") + 1] == "default"
    assert argv[argv.index("--add-dir") + 1] == str(run_dir)
    tools = argv[argv.index("--allowedTools") + 1].split(",")
    assert "Write" not in tools and "Edit" not in tools  # a bare Write writes anywhere
    assert "Edit(./**)" in tools and f"Edit({_rule_path(str(run_dir))}/**)" in tools
    assert "Bash(swarm:*)" in tools and "Read" in tools


def test_rule_paths_use_the_form_claude_matches():
    if Path("C:\\").exists():
        assert _rule_path("C:\\Users\\me\\runs") == "//c/Users/me/runs"  # `//C:/…` matches nothing
    else:
        assert _rule_path("/home/me/runs") == "//home/me/runs"


def test_bypass_sessions_are_unchanged():
    argv = _argv(permission_mode="bypass", allowed_tools=["Read", "Write"], writable_dirs=["x"])
    assert "--dangerously-skip-permissions" in argv
    assert "--add-dir" not in argv and argv[argv.index("--allowedTools") + 1] == "Read,Write"


def test_a_state_save_waits_out_a_reader_holding_the_file(tmp_path, monkeypatch):
    """On Windows a concurrent reader makes os.replace fail; the save must not."""
    state = RunState(run_id="R1", harness_id="h", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(tmp_path / "R1"))
    real = Path.replace
    calls = {"n": 0}

    def flaky(self, target):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", flaky)
    state.update(status="running")
    assert RunState.load(tmp_path / "R1").status == "running" and calls["n"] == 4


def test_msg_board_and_post_take_as(tmp_path, monkeypatch, capsys):
    """The board protocol tells every role `swarm msg board --as <role>`; it used to be a usage error."""
    from swarm.cli import main
    from swarm.events import EventBus
    from swarm.org import TeamLibrary, compose
    from swarm.runner import Runner, create_run

    root = Path(__file__).resolve().parent / "fixtures" / "library"
    spec = compose(TeamLibrary(root / "teams").get("solo"), None)
    state = create_run(spec, tmp_path, workspace=tmp_path, inputs={"task": "t"}, runs_root=tmp_path / "runs", run_id="R1")
    Runner(spec, tmp_path, state, EventBus())  # seeds the run's board and channels
    monkeypatch.setenv("SWARM_RUN_ID", "R1")
    monkeypatch.setenv("SWARM_RUNS", str(tmp_path / "runs"))
    assert main(["msg", "post", "--as", "builder", "changing auth, hands off"]) == 0
    assert main(["msg", "board", "--as", "tester", "--all"]) == 0
    assert "changing auth, hands off" in capsys.readouterr().out
