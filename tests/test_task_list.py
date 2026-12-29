"""The optional task list: the `tasks` feature and how the terminal shows it."""

import io

from rich.console import Console

from opalabot import terminal as T
from opalabot.cli_render import TerminalEventRenderer
from opalabot.prompt_profiles import DEFAULT_FEATURES, feature_tool_names


def test_the_task_list_is_off_until_its_feature_is_chosen():
    assert "update_task_list" not in feature_tool_names(DEFAULT_FEATURES)
    assert feature_tool_names(["tasks"]) == {"update_task_list"}


def test_the_terminal_draws_the_steps_as_written(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(T, "console", Console(file=out, width=80))
    TerminalEventRenderer().handle({"event": "task_list", "tasks": [
        {"content": "Read [draft]", "status": "completed"},
        {"content": "Rewrite", "status": "in_progress"},
        {"content": "Check", "status": "pending"},
    ]})
    assert [line.strip() for line in out.getvalue().splitlines() if line.strip()] == [
        "✔ Read [draft]", "▸ Rewrite", "○ Check"]


def test_only_a_front_end_that_draws_the_list_gets_the_tool():
    from types import SimpleNamespace

    from opalabot import agent_stdin
    from opalabot.prompt_surface import body_for_surface, tools_for_surface

    tools = [SimpleNamespace(name=name) for name in ("read_file", "update_task_list", "open_file")]
    body = "* **Show progress:** list the steps with `update_task_list`."
    seen = {}
    try:
        for surface in (None, agent_stdin.REPLY_SURFACE_BACKGROUND,
                        agent_stdin.REPLY_SURFACE_TERMINAL, agent_stdin.REPLY_SURFACE_CLIENT):
            agent_stdin.set_reply_surface(surface)
            seen[surface] = ([tool.name for tool in tools_for_surface(tools)], bool(body_for_surface(body)))
    finally:
        agent_stdin.set_reply_surface(None)
    assert seen == {
        None: (["read_file", "open_file"], False),
        "background": (["read_file"], False),
        "terminal": (["read_file", "update_task_list"], True),
        "client": (["read_file", "update_task_list"], True),
    }
