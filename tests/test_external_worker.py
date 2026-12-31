"""Claude Code and Antigravity CLI as the project's agents (opalabot/external_worker.py).

The agent is a scripted ACP process; no real agent runs here and nobody's sign-in is read.
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("acp", reason="needs the agent-client-protocol package")

import opalabot.agent_stdin as agent_stdin  # noqa: E402
import opalabot.memgpt_runtime as runtime  # noqa: E402
import opalabot.tools as tools  # noqa: E402
from agenticblocks.blocks.llm.agent import AgentInput  # noqa: E402
from opalabot import external_worker  # noqa: E402
from opalabot.external_chats import ExternalChats  # noqa: E402
from opalabot.external_worker import ExternalHelper, ExternalWorkerError, helper_sessions, worker_agent_for  # noqa: E402
from opalabot.project import ProjectData, ProjectStore, validated_project_agent  # noqa: E402

SCRIPTED = [sys.executable, str(Path(__file__).with_name("acp_scripted_helper.py"))]


@pytest.fixture
def project(tmp_path, monkeypatch):
    from opalabot import models_store

    monkeypatch.setenv("OPALABOT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(external_worker, "_sessions_path", lambda: tmp_path / "home" / "helper_sessions.json")
    monkeypatch.setattr(models_store, "_MODELS_STORE_PATH", tmp_path / "models_store.json")
    monkeypatch.setattr(agent_stdin, "print_event", lambda *_a, **_k: None)
    folder = tmp_path / "proj"
    skill = folder / "skills" / "reader"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: reader\ndescription: Reads.\nrole: helper\n---\nSKILL BODY\n", encoding="utf-8")
    (folder / "skills.yaml").write_text("skills: [reader]\n", encoding="utf-8")
    yield ProjectData(name="t", project_name="t", project_path=str(folder), model="ollama/main",
                      worker_model="ollama/small", worker_agent="claude", mode="auto")
    tools.set_worker_context(False)


@pytest.fixture
def scripted(monkeypatch):
    def use(turn, *flags):
        env = {**os.environ, "HELPER_TURN": turn}
        monkeypatch.setattr(external_worker, "_program", lambda _agent: ([*SCRIPTED, *flags], env))
    return use


def run(project, agent="claude", **callbacks):
    helper = ExternalHelper(agent, project_path=project.project_path, system_prompt="SYSTEM", **callbacks)
    return asyncio.run(asyncio.wait_for(helper.run(AgentInput(prompt="the job")), 60))


def answers(monkeypatch, value):
    asked = []

    async def ask(prompt, **fields):
        asked.append((prompt, fields))
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(agent_stdin, "request_user_input", ask)
    return asked


# ─── The setting ─────────────────────────────────────────────────────────────

def test_the_agents_are_stored_with_the_project_and_validated(tmp_path):
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    stored = store.create(name="p", project_name="p", project_path=str(tmp_path / "p"), mode="auto", model="")
    assert (stored.chat_agent, stored.worker_agent) == ("", "")
    stored.chat_agent, stored.worker_agent = "antigravity", "claude"
    store.save(stored)
    loaded = ProjectStore(db_path=str(tmp_path / "s.db")).load("p")
    assert (loaded.chat_agent, loaded.worker_agent) == ("antigravity", "claude")
    listed = next(row for row in store.list_projects() if row["name"] == "p")
    assert (listed["chat_agent"], listed["worker_agent"]) == ("antigravity", "claude")
    live = ProjectData(name="p")
    live.apply_settings_from(loaded)
    assert live.worker_agent == "claude"
    assert validated_project_agent(None) == "" and validated_project_agent("claude") == "claude"
    with pytest.raises(ValueError, match="Unknown agent 'other'"):
        validated_project_agent("other")


def test_a_more_specific_choice_of_model_wins(project):
    assert worker_agent_for(project, {}) == "claude"
    assert worker_agent_for(project, {"model": "worker"}) == "claude"
    assert worker_agent_for(project, {"model": "ollama/pinned"}) == ""
    assert worker_agent_for(project, {"model": "default"}) == ""
    project.chat_worker_model = "ollama/of-this-chat"
    assert worker_agent_for(project, {}) == ""


# ─── A run ───────────────────────────────────────────────────────────────────

def test_a_run_gives_the_report_and_what_the_tools_did(project, scripted):
    scripted("report")
    published, calls = [], []
    out = run(project, publish=lambda event, payload: published.append((event, payload["content"])),
              on_tool=lambda phase, call: calls.append((phase, call["tool"], call.get("ok"))))
    seen = json.loads(out.response)
    assert seen["prompt"].startswith("the job\n\n[OpalaBot] You are a helper: do not create") and seen["mode"] == "default"
    assert seen["meta"]["systemPrompt"] == {"append": "SYSTEM"}
    options = seen["meta"]["claudeCode"]["options"]
    assert options["persistSession"] is False and {"Edit", "Write"} <= set(options["disallowedTools"])
    assert calls == [("start", "read_file", None), ("end", "read_file", True),
                     ("start", "search", None), ("end", "search", False)]
    assert out.tool_calls_made == 2 and [(r.tool, r.ok, r.error) for r in out.tool_calls] == [
        ("read_file", True, ""), ("search", False, "no index")]
    assert ("thought", "hmm") in published
    assert helper_sessions("claude") == set()


def test_antigravity_leaves_its_auto_mode_and_its_session_is_not_a_chat(project, scripted, monkeypatch):
    scripted("report")
    assert json.loads(run(project, "antigravity").response)["mode"] == "default"
    assert helper_sessions("antigravity") == {"h1"} and helper_sessions("claude") == set()

    class Listed:
        label, abilities = "Antigravity CLI", {}

        async def list_chats(self, _cwd):
            return [{"id": "h1", "name": "helper"}, {"id": "c1", "name": "chat"}]

    chats = ExternalChats(dict, str)
    chats._agents = {"antigravity": Listed()}
    listing = asyncio.run(chats.list_chats("x"))
    assert [chat["id"] for chat in listing["chats"]] == ["ext:antigravity:c1"]


def test_without_the_mode_it_needs_nothing_runs(project, scripted):
    scripted("report", "no-modes")
    with pytest.raises(ExternalWorkerError, match="does not offer the 'default' mode"):
        run(project, "antigravity")


def test_a_change_of_a_project_file_stops_the_run_and_fails_it(project, scripted):
    scripted("edit")
    with pytest.raises(ExternalWorkerError, match=r"changed a file of the project.*main\.tex"):
        run(project, "antigravity")


@pytest.mark.parametrize("turn", ["edit_scratch", "edit_outside"])
def test_a_file_that_is_not_the_projects_is_no_change(project, scripted, turn):
    scripted(turn)
    assert run(project, "antigravity").response == "done"


def test_a_command_is_asked_of_the_user_and_an_edit_refused(project, scripted, monkeypatch):
    asked = answers(monkeypatch, "yes")
    scripted("ask_command")
    assert run(project).response == "ok"
    (prompt, fields), = asked
    assert prompt == "Claude Code: ls" and fields["default"] == "no" and fields["extra"]["choices"]
    scripted("ask_edit")
    refused = run(project).response
    assert refused.startswith("nope\n\n[Permission refused") and "- Write main.tex" in refused
    assert len(asked) == 1


@pytest.mark.parametrize("failure", [asyncio.TimeoutError(), agent_stdin.UnattendedTurnError("nobody")])
def test_a_question_nobody_answers_is_a_refusal(project, scripted, monkeypatch, failure):
    answers(monkeypatch, failure)
    scripted("ask_command")
    assert run(project).response.startswith("nope\n\n[Permission refused")


def test_stopping_the_turn_stops_the_agent(project, scripted):
    scripted("wait")

    async def scenario():
        started = asyncio.Event()
        helper = ExternalHelper("claude", project_path=project.project_path, system_prompt="",
                                publish=lambda *_: started.set())
        task = asyncio.create_task(helper.run(AgentInput(prompt="x")))
        await asyncio.wait_for(started.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return helper._process

    assert not asyncio.run(scenario()).alive


# ─── run_skill ───────────────────────────────────────────────────────────────

def delegate(project):
    memgpt = SimpleNamespace(internal_history=[], _skill_run_history=[])
    tool = runtime.build_run_skill_tool(
        memgpt, project.project_path, project_model=project.model, project_worker=project.worker_model,
        _project_ref=project)
    return asyncio.run((getattr(tool, "_func", None) or tool)("reader", "count the words"))


def test_run_skill_delegates_to_the_projects_agent(project, scripted, monkeypatch):
    monkeypatch.setattr(runtime, "LLMAgentBlock", lambda **_: pytest.fail("a catalog model ran"))
    monkeypatch.setattr("opalabot.config.get_git_strategy", lambda: "none")
    scripted("report")
    result = delegate(project)
    assert "[helper 'reader' finished]" in result and "count the words" in result and "SKILL BODY" in result
    assert "(Tool calls made by the helper: 2)" in result and "search failed: no index" in result


def test_a_worker_that_cannot_start_is_reported_and_replaced_by_nothing(project, monkeypatch):
    monkeypatch.setattr(runtime, "LLMAgentBlock", lambda **_: pytest.fail("a catalog model ran"))
    monkeypatch.setattr("opalabot.config.get_git_strategy", lambda: "none")
    monkeypatch.setattr("opalabot.external_chats.is_enabled", lambda: False)
    result = delegate(project)
    assert "turned off" in result and "was not run on another model" in result
    assert runtime._is_failed_worker_result(result)


def test_the_catalog_names_the_agent_that_runs_the_helper(project):
    from opalabot.skills import active_skills

    skills = [s for s in active_skills(project.project_path) if s["name"] == "reader"]
    assert "[model: Claude Code; vision: yes]" in runtime._skill_catalog(skills, project.model, project.worker_model, project)
    project.worker_agent = ""
    assert "[model: ollama/small;" in runtime._skill_catalog(skills, project.model, project.worker_model, project)


def test_the_settings_endpoint_stores_the_agents_and_refuses_an_unknown_one(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    from opalabot import config
    from opalabot.ide_server import AsyncHTTPServer

    db = str(tmp_path / "s.db")
    monkeypatch.setattr(config, "DEFAULT_DB_PATH", db)
    folder = tmp_path / "p"
    folder.mkdir()
    ProjectStore(db_path=db).create(name="p", project_name="p", project_path=str(folder), mode="auto", model="")
    server, responses = AsyncHTTPServer(), []
    server.send_response = lambda _w, status, body, _type="": responses.append((status, json.loads(body)))

    def update(**fields):
        data = json.dumps({"project_name": "p", "db": db, **fields}).encode()
        asyncio.run(server.route_api("POST", "/api/opalabot/update-project", {}, {}, data, MagicMock()))
        return responses.pop()

    status, answer = update(chat_agent="claude", worker_agent="antigravity")
    assert (status, answer["chat_agent"], answer["worker_agent"]) == (200, "claude", "antigravity")
    assert update(description="x")[1]["worker_agent"] == "antigravity"
    status, answer = update(worker_agent="other")
    assert status == 400 and "Unknown agent" in answer["error"]
    assert ProjectStore(db_path=db).load("p").worker_agent == "antigravity"
