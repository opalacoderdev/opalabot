"""The ACP bridge: an agent process as the events the window's chat handles.

Every test runs a real process over real pipes, which plays the turns of
`acp_scripted_agent.py`.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("acp", reason="needs the agent-client-protocol package")

from acp import schema  # noqa: E402

from opalabot import acp_client  # noqa: E402
from opalabot.acp_client import AcpAgent, AcpBusy, AcpError  # noqa: E402

SCRIPTED = [sys.executable, str(Path(__file__).with_name("acp_scripted_agent.py"))]


def say(text):
    return [schema.TextContentBlock(type="text", text=text)]


class Window:
    """Records the events; answers questions with `answers`, in order."""

    def __init__(self, *answers):
        self.events = []
        self.answers = list(answers)
        self.agent = None
        self.failures = []

    def __call__(self, session_id, event):
        self.events.append(event)
        if event["event"] == "input_request":
            asyncio.get_running_loop().call_soon(self._answer, event["id"])

    def _answer(self, request_id):
        while self.answers:
            try:
                assert self.agent.answer(request_id, self.answers.pop(0))
                return
            except AcpError as exc:
                self.failures.append(str(exc))

    def named(self, name):
        return [event for event in self.events if event["event"] == name]

    def names(self):
        return [event["event"] for event in self.events]

    async def until(self, name):
        async with asyncio.timeout(20):
            while not self.named(name):
                await asyncio.sleep(0.01)


def play(scenario, *answers, command=SCRIPTED, **options):
    """Run `scenario(agent, window, session_id)` on a started agent, and end the process."""

    async def run():
        window = Window(*answers)
        agent = window.agent = AcpAgent(command, window, label="Scripted", **options)
        await agent.start()
        try:
            session = await agent.new_session("/p")
            await asyncio.wait_for(scenario(agent, window, session), 60)
        finally:
            await agent.close()
        assert agent._process.returncode is not None
        return window

    return asyncio.run(run())


def turn(name, *answers, **options):
    reasons = []

    async def scenario(agent, window, session):
        reasons.append(await agent.prompt(session, say(name)))

    window = play(scenario, *answers, **options)
    window.reason = reasons[0]
    return window


# ─── A turn ──────────────────────────────────────────────────────────────────

def test_a_turn_becomes_the_events_of_the_chat():
    window = turn("everything")
    assert window.reason == "end_turn"
    assert window.names() == [
        "config_options", "agent_started", "thought", "tool_call", "tool_result", "tool_call", "tool_result",
        "task_list", "token_usage", "available_commands", "stream_chunk", "stream_chunk", "stream_chunk",
        "session_title", "agent_response", "agent_finished",
    ]
    call, edit = window.named("tool_call")
    assert (call["tool"], call["summary"], call["arguments"]) == ("read_file", "main.tex", {"path": "main.tex"})
    assert call["locations"] == [{"path": "main.tex", "line": 4}]
    assert (edit["tool"], edit["kind"]) == ("Edit main.tex", "edit")
    result, failed = window.named("tool_result")
    assert (result["tool"], result["result"], result["is_error"]) == ("read_file", "the file", False)
    assert failed["is_error"] and failed["diffs"] == [{"path": "main.tex", "old_text": "a", "new_text": "b"}]
    assert window.named("agent_response")[0]["response"] == "Hello\n\nBye"
    usage = window.named("token_usage")[0]
    assert (usage["prompt_tokens"], usage["context_window"]) == (10, 100)


def test_text_after_a_tool_call_is_a_new_paragraph():
    window = turn("tool between texts")
    assert window.named("agent_response")[0]["response"] == "Looking.\n\nFound it."


def test_a_turn_cut_short_shows_what_was_said_and_why_it_stopped():
    window = turn("limit")
    assert window.reason == "max_tokens"
    assert window.names()[-3:] == ["agent_response", "error", "agent_finished"]
    assert "output limit" in window.named("error")[0]["message"]


def test_a_refused_turn_shows_the_agents_reason():
    window = turn("refused")
    assert window.reason == "error"
    assert window.named("error")[0]["message"] == "No model is set"
    assert not window.named("agent_response")


def test_a_message_longer_than_the_default_pipe_line_arrives_whole():
    assert len(turn("long").named("agent_response")[0]["response"]) == 300_000


def test_a_second_turn_is_refused_while_one_runs():
    async def scenario(agent, window, session):
        first = asyncio.create_task(agent.prompt(session, say("wait")))
        await window.until("stream_chunk")
        with pytest.raises(AcpBusy):
            await agent.prompt(session, say("limit"))
        await agent.cancel(session)
        await first
        assert await agent.prompt(session, say("limit")) == "max_tokens"

    play(scenario)


def test_content_the_agent_does_not_take_is_refused_before_it_is_sent():
    async def scenario(agent, window, session):
        image = schema.ImageContentBlock(type="image", data="AA==", mime_type="image/png")
        with pytest.raises(AcpError, match="does not take image"):
            await agent.prompt(session, [image])
        assert "agent_started" not in window.names()

    play(scenario)


# ─── Questions ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer, chosen", [("yes", "ok"), ("always", "ok-all"), ("no", "nope")])
def test_an_answer_reaches_the_agent_as_its_own_option(answer, chosen):
    window = turn("ask", answer)
    question = window.named("input_request")[0]
    assert (question["prompt"], question["type"]) == ("run_command(ls)", "confirm")
    assert question["options"] == ["no", "yes", "always"]
    assert window.named("agent_response")[0]["response"] == chosen
    assert window.named("input_request_closed")[0]["id"] == question["id"]


def test_an_edit_is_asked_with_its_file_and_its_passages():
    question = turn("ask to edit", "yes").named("input_request")[0]
    assert question["kind"] == "edit" and len(question["diffs"]) == 2
    [change] = question["changes"]
    assert change["path"] == "sub/main.tex" and not change["created"]
    replaced, removed = change["passages"]
    assert replaced["before"][-1] == {"text": "radians", "changed": True}
    assert replaced["after"][-1] == {"text": "rad", "changed": True}
    assert removed["after"] == []


def test_refusing_is_possible_when_the_agent_offers_no_refusal():
    assert turn("ask without refusal", "no").named("agent_response")[0]["response"] == "dismissed"


def test_an_unknown_answer_is_an_error_and_never_an_approval():
    window = turn("ask", "maybe", "no")
    assert "not an answer" in window.failures[0]
    assert window.named("agent_response")[0]["response"] == "nope"


def test_a_plan_opens_the_review_and_an_edited_one_is_not_approved():
    edited = json.dumps({"response": "yes", "editedContent": "# Other"})
    window = turn("plan", edited, json.dumps({"response": "yes", "editedContent": "# Plan"}))
    assert window.named("input_request")[0]["markdown_content"] == "# Plan"
    assert "edited plan" in window.failures[0]
    assert window.named("agent_response")[0]["response"] == "ok"


# ─── Stopping ────────────────────────────────────────────────────────────────

def test_stopping_ends_the_turn_and_dismisses_its_question():
    async def scenario(agent, window, session):
        running = asyncio.create_task(agent.prompt(session, say("ask and wait")))
        await window.until("input_request")
        assert await agent.cancel(session)
        assert await running == "cancelled"
        assert not await agent.cancel(session)
        assert not agent.answer(window.named("input_request")[0]["id"], "yes")

    window = play(scenario)
    assert window.named("stream_chunk")[0]["content"] == "dismissed"
    assert window.names()[-2:] == ["cancelled", "agent_finished"]


def test_an_agent_that_ignores_the_stop_loses_its_process(monkeypatch):
    monkeypatch.setattr(acp_client, "CANCEL_TIMEOUT", 0.3)

    async def scenario(agent, window, session):
        running = asyncio.create_task(agent.prompt(session, say("deaf")))
        await window.until("stream_chunk")
        await agent.cancel(session)
        assert await running == "cancelled"
        with pytest.raises(AcpError):
            await agent.new_session("/p")

    assert not play(scenario).named("error")


def test_a_caller_that_goes_away_stops_the_agent_first():
    async def scenario(agent, window, session):
        running = asyncio.create_task(agent.prompt(session, say("wait")))
        await window.until("stream_chunk")
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
        assert window.names()[-2:] == ["cancelled", "agent_finished"]
        assert agent.running_session is None

    play(scenario)


# ─── The process ─────────────────────────────────────────────────────────────

def test_a_process_lost_in_a_turn_is_an_error_with_its_log():
    window = turn("crash")
    assert window.reason == "error"
    assert window.named("agent_response")[0]["response"] == "so far"
    message = window.named("error")[0]["message"]
    assert "exit code 7" in message and "engine on fire" in message


@pytest.mark.parametrize("command, env, reason", [
    ([*SCRIPTED, "crash-at-start"], {}, "exit code 3.*\n\nno engine here"),
    (SCRIPTED, {"SCRIPTED_PROTOCOL": "2"}, "speaks version 2"),
    (["/nowhere/agent"], {}, "could not be started"),
])
def test_an_agent_that_cannot_start_says_why(command, env, reason):
    async def run():
        agent = AcpAgent(command, Window(), label="Scripted", env={**os.environ, **env})
        with pytest.raises(AcpError, match=reason):
            await agent.start()
        assert not agent.alive

    asyncio.run(run())


# ─── Sessions ────────────────────────────────────────────────────────────────

def test_a_chat_is_reopened_with_its_messages_in_order():
    async def scenario(agent, window, session):
        before = len(window.events)
        messages = await agent.load_session("s1", "/p")
        assert [m["content"] for m in messages] == [
            f"{kind} {number}" for number in range(30) for kind in ("question", "answer")]
        assert messages[0]["role"] == "user" and messages[1]["role"] == "assistant"
        assert [event["event"] for event in window.events[before:]] == ["config_options"]
        assert await agent.prompt("s1", say("limit")) == "max_tokens"

    play(scenario)


def test_chats_options_and_refusals():
    async def scenario(agent, window, session):
        assert agent.version == "9.9"
        assert [chat["id"] for chat in await agent.list_sessions("/p")] == ["s1", "s2"]
        assert agent.options(session)[0]["value"] == "small"
        assert (await agent.set_option(session, "model", "large"))[0]["value"] == "large"
        assert [choice["name"] for choice in agent.options(session)[0]["choices"]] == ["SMALL", "LARGE"]
        with pytest.raises(AcpError, match="not in that folder"):
            await agent.new_session("/forbidden")
        with pytest.raises(AcpError, match="is not open"):
            await agent.prompt("other", say("wait"))

    play(scenario)


def test_files_are_not_offered_to_the_agent():
    assert turn("client").named("agent_response")[0]["response"] == "read=False write=False"
