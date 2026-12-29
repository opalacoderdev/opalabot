"""Claude Code and Antigravity CLI in the chat (opalabot/external_chats.py, agent_chat.py).

The agent is `acp_scripted_agent.py`, a real process; no real agent runs here and
nobody's sign-in is read.
"""

import asyncio
import base64
import json
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

pytest.importorskip("acp", reason="needs the agent-client-protocol package")

from opalabot import agent_chat, agent_hook, claude_agent, external_access, external_chats  # noqa: E402
from opalabot.acp_client import AcpError, AcpSignedOut  # noqa: E402
from opalabot.agent_chat import CONTEXT_URI, AgentChats, editor_context, message_blocks, without_context  # noqa: E402
from opalabot.agent_clis import AgentCliError  # noqa: E402
from opalabot.external_chats import ExternalChats, make_id, named_chat, split_id  # noqa: E402

SCRIPTED = [sys.executable, str(Path(__file__).with_name("acp_scripted_agent.py"))]
CHAT = "ext:claude:s1"


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setattr(external_access, "is_enabled", lambda: False)
    monkeypatch.setattr(external_chats, "is_enabled", lambda: True)
    monkeypatch.setattr(agent_chat, "chat_agent_search_path", lambda: os.environ["PATH"])
    monkeypatch.setattr(claude_agent, "installed", lambda: True)


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "thesis"
    folder.mkdir()
    (folder / "main.tex").write_text("one\ntwo\n", encoding="utf-8")
    return folder


def use(project, scenario, command=SCRIPTED):
    """Run `scenario(chats, ask)` with the scripted agent in Claude Code's place."""

    async def run():
        chats = ExternalChats(lambda: dict(os.environ), lambda name: str(project) if name == "thesis" else "")
        chats._agents = {"claude": AgentChats(chats._environment, lambda path: (command, {}), label="Claude Code")}

        async def ask(method, path, chat_id=CHAT, **data):
            data = {"project_name": "thesis", **data}
            if path.startswith("/api/"):
                return await chats.handle(path, method, {}, data, chat_id)
            return await chats.handle_general(path, method, {}, data)

        try:
            return await asyncio.wait_for(scenario(chats, ask), 60)
        finally:
            await chats.restart()

    return asyncio.run(run())


def message(project, text, **fields):
    return {"chat_id": CHAT, "project_path": str(project), "prompt": text, "display_prompt": text, **fields}


async def until(events, name):
    async with asyncio.timeout(20):
        while name not in [event["event"] for event in events]:
            await asyncio.sleep(0.01)


# ─── Which chat is whose ─────────────────────────────────────────────────────

def test_a_chat_id_tells_its_agent():
    assert split_id(make_id("claude", "a:b")) == ("claude", "a:b")
    for wrong in ("ext:other:x", "ext:claude:", "ext:claude", "3f1b", ""):
        with pytest.raises(ValueError):
            split_id(wrong)
    assert named_chat({"chat_id": [CHAT]}, {}) == CHAT
    assert named_chat({}, {"source_chat_id": CHAT}) == CHAT
    assert named_chat({"chat_id": ["3f1b"]}, {"chat_id": None}) == "" and named_chat({}, []) == ""


def test_a_chat_from_its_creation_to_its_title(project):
    events = []

    async def scenario(chats, ask):
        status, created = await ask("POST", "create", agent="claude")
        assert (status, created["id"], created["agent"], created["auto_title_pending"]) == (200, CHAT, "claude", True)
        assert created["options"][0]["value"] == "small"
        await chats.run(message(project, "everything"), events.append)
        assert await ask("POST", "/api/chat/auto-title") == (
            200, {"renamed": True, "name": "Greetings", "auto_title_pending": False, "chat_id": CHAT})
        _, listing = await ask("GET", "list")
        assert listing["chats"][0]["id"] == CHAT and listing["chats"][0]["agent"] == "claude"
        assert listing["agents"] == [{"id": "claude", "label": "Claude Code", "can_rename": True, "can_delete": True}]
        _, usage = await ask("GET", "/api/chat/context-usage")
        assert (usage["context_usage"]["prompt_tokens"], usage["context_window"]) == (10, 100)
        _, commands = await ask("GET", "/api/opalabot/slash-commands")
        assert commands["commands"][0]["name"] == "/compact"
        _, changed = await ask("POST", "/api/external-chats/option", option_id="model", value="large")
        assert changed["options"][0]["value"] == "large"

    use(project, scenario)
    assert events[0]["event"] == "agent_started" and "agent_response" in [event["event"] for event in events]
    assert {event["chat_id"] for event in events if "chat_id" in event} == {CHAT}


def test_a_chat_is_renamed_and_deleted_by_its_agent(project):
    async def scenario(chats, ask):
        await ask("POST", "create", agent="claude")
        assert (await ask("POST", "/api/chat/rename", new_name=" \n"))[0] == 502
        assert await ask("POST", "/api/chat/rename", new_name=" A  name longer than the agent keeps") == (
            200, {"status": "ok", "name": "A name longer than t"})
        events = []
        turn = asyncio.create_task(chats.run(message(project, "wait"), events.append))
        await until(events, "stream_chunk")
        status, refused = await ask("POST", "/api/chat/delete")
        assert status == 502 and "running a turn" in refused["error"]
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        assert (await ask("POST", "/api/chat/delete"))[0] == 200

    use(project, scenario)


def test_an_agent_that_cannot_rename_or_delete_says_so(project):
    async def scenario(chats, ask):
        _, listing = await ask("GET", "list")
        assert not listing["agents"][0]["can_rename"] and not listing["agents"][0]["can_delete"]
        for path in ("/api/chat/rename", "/api/chat/delete"):
            assert (await ask("POST", path, new_name="x"))[0] == 502

    use(project, scenario, [*SCRIPTED, "old"])


def test_what_only_the_built_in_agent_does_is_refused(project):
    async def scenario(chats, ask):
        for method, path in (("POST", "/api/chat/truncate"), ("POST", "/api/chat/branch"), ("POST", "/api/chat/model"),
                             ("POST", "/api/opalabot/message"), ("POST", "/api/opalabot/slash-command"),
                             ("POST", "/api/monitors"), ("GET", "/api/chat/thoughts")):
            status, refused = await ask(method, path)
            assert (status, refused["reason"]) == (409, "external_chat") and "Claude Code" in refused["error"], path
        assert chats.agents["claude"]._agent is None  # refused without starting anything

    use(project, scenario)


def test_an_agent_that_fails_does_not_hide_the_others(project):
    async def scenario(chats, ask):
        class Failing:
            label, abilities, error = "Antigravity CLI", {"can_rename": False, "can_delete": False}, None
            busy = False

            async def list_chats(self, cwd):
                raise self.error

            async def restart(self):
                return True

        failing = chats._agents["antigravity"] = Failing()
        for error, code in ((AcpError("it broke"), ""), (AcpSignedOut("nobody is signed in"), "signed_out")):
            failing.error = error
            status, listing = await ask("GET", "list")
            assert status == 200 and listing["chats"][0]["id"] == CHAT
            assert [agent["id"] for agent in listing["agents"]] == ["claude"]
            assert (listing["problems"][0]["error"], listing["problems"][0]["code"]) == (str(error), code)
        failing.error = AgentCliError("not_found", "no agy")  # not installed: absent, and no problem
        assert (await ask("GET", "list"))[1]["problems"] == []

    use(project, scenario)


def test_a_request_that_cannot_be_answered_says_why(project, monkeypatch):
    async def scenario(chats, ask):
        assert (await ask("GET", "list", project_name="absent"))[0] == 404
        assert (await ask("GET", "/api/chat/history", project_name="absent"))[0] == 404
        assert (await ask("GET", "/api/chat/history", chat_id="ext:other:1"))[0] == 400
        assert (await ask("GET", "nothing"))[0] == 404
        assert (await ask("POST", "create", agent="other"))[0] == 503
        monkeypatch.setattr(claude_agent, "installed", lambda: False)
        assert (await ask("GET", "list"))[1]["agents"] == []
        assert (await ask("POST", "create", agent="claude"))[1]["reason"] == "not_installed"

    use(project, scenario)


# ─── Turns ───────────────────────────────────────────────────────────────────

def test_an_earlier_chat_is_read_from_the_agent(project):
    async def scenario(chats, ask):
        status, history = await ask("GET", "/api/chat/history")
        assert status == 200 and len(history["history"]) == 60 and history["chat_id"] == CHAT
        assert history["options"][0]["value"] == "large" and history["activity"] == []
        events = []
        await chats.run(message(project, "limit"), events.append)
        assert "error" in [event["event"] for event in events]

    use(project, scenario)


def test_the_chat_on_screen_is_read_while_its_turn_runs(project):
    async def scenario(chats, ask):
        await ask("POST", "create", agent="claude")
        events = []
        turn = asyncio.create_task(chats.run(message(project, "wait"), events.append))
        await until(events, "stream_chunk")
        assert (await ask("GET", "/api/chat/history"))[1]["history"] == [{"role": "user", "content": "wait"}]
        assert (await ask("POST", "settings", enabled=False))[0] == 409  # not while a turn runs
        turn.cancel()  # how the server stops a turn
        with pytest.raises(asyncio.CancelledError):
            await turn
        assert [event["event"] for event in events].count("cancelled") == 1
        await chats.run(message(project, "limit"), events.append)  # the next one runs

    use(project, scenario)


def test_a_question_of_the_agent_is_answered_through_the_chat(project):
    async def scenario(chats, ask):
        await ask("POST", "create", agent="claude")
        events = []

        def emit(event):
            events.append(event)
            if event["event"] == "input_request":
                assert not chats.answer("another", "yes")
                assert chats.answer(event["id"], "yes")

        await chats.run(message(project, "ask"), emit)
        return next(event for event in events if event["event"] == "agent_response")

    assert use(project, scenario)["response"] == "ok"


def test_a_lost_agent_is_started_again_for_the_next_message(project):
    async def scenario(chats, ask):
        await ask("POST", "create", agent="claude")
        events = []
        await chats.run(message(project, "crash"), events.append)
        assert "exit code 7" in next(event for event in events if event["event"] == "error")["message"]
        events.clear()
        await chats.run(message(project, "limit"), events.append)
        assert "half an ans" in next(event for event in events if event["event"] == "agent_response")["response"]

    use(project, scenario)


def test_the_changes_of_a_turn_can_be_undone(project, monkeypatch):
    """A turn over the real checkpoint code."""
    from opalabot import config

    monkeypatch.setenv("SCRIPTED_PROJECT", str(project))
    strategy = ["shadow"]
    monkeypatch.setattr(config, "get_git_strategy", lambda: strategy[0])
    events = []

    async def scenario(chats, ask):
        await ask("POST", "create", agent="claude")
        await chats.run(message(project, "edit main"), events.append)
        closed = next(event for event in events if event["event"] == "checkpoint_finalized")
        assert closed["success"] and closed["changed_files"] == ["main.tex"]
        events.clear()
        strategy[0] = "none"  # the user wants no checkpoints
        await chats.run(message(project, "edit main"), events.append)
        assert "checkpoint_finalized" not in [event["event"] for event in events]

    use(project, scenario)
    assert (project / "main.tex").read_text(encoding="utf-8") == "one\ntwo\nadded\nadded\n"


def test_a_restart_ends_the_process_and_refuses_during_a_turn(project):
    async def scenario(chats, ask):
        await ask("GET", "list")
        first = chats.agents["claude"]._agent
        assert await chats.restart() is True and not first.alive
        assert (await ask("GET", "list"))[0] == 200 and chats.agents["claude"]._agent is not first
        chats.agents["claude"]._turns = 1
        assert await chats.restart() is False and chats.agents["claude"]._agent.alive
        chats.agents["claude"]._turns = 0

    use(project, scenario)


def test_the_window_tools_are_given_only_with_external_access(project, monkeypatch, tmp_path):
    monkeypatch.delenv("OPALABOT_HOME", raising=False)
    assert AgentChats._window_server(str(project)) == []
    monkeypatch.setattr(external_access, "is_enabled", lambda: True)
    (server,) = AgentChats._window_server(str(project))
    assert server.args[-3:] == ["mcp", "--project", str(project)] and server.env == []
    monkeypatch.setenv("OPALABOT_HOME", str(tmp_path))
    assert [(v.name, v.value) for v in AgentChats._window_server("/p")[0].env] == [("OPALABOT_HOME", str(tmp_path))]


# ─── The message ─────────────────────────────────────────────────────────────

def test_what_the_user_looks_at_goes_with_the_message_and_comes_off_the_history():
    data = {"prompt": "Fix this", "current_file": "main.tex", "open_files": ["main.tex", "refs.bib"],
            "selected_text": "teh"}
    text, context = message_blocks(data)
    assert text.text == "Fix this"
    assert all(part in context.resource.text for part in ("main.tex", "refs.bib", "teh"))
    stored = f"Fix this\n\n[Content of {context.resource.uri}]\n{context.resource.text}\n[End of {context.resource.uri}]"
    assert without_context(stored) == "Fix this" == without_context("Fix this")
    assert editor_context({}) == ""
    assert [block.type for block in message_blocks({"prompt": "/compact", "current_file": "main.tex"})] == ["text"]


def test_the_editor_context_is_taken_off_as_claude_code_stores_it():
    tag = f'\n<context ref="{CONTEXT_URI}">\nFile in the editor: main.tex\n</context>'
    assert without_context(f"Fix it{CONTEXT_URI}{tag}") == "Fix it"
    attached = '\n<context ref="notes.txt">\nabc\n</context>'
    assert without_context(f"Read thisnotes.txt{CONTEXT_URI}{attached}{tag}") == f"Read thisnotes.txt{attached}"
    assert without_context(f"What is {CONTEXT_URI}?") == f"What is {CONTEXT_URI}?"


def test_attachments_keep_their_kind(tmp_path):
    original = tmp_path / "paper.pdf"
    original.write_bytes(b"%PDF")
    encode = lambda data: base64.b64encode(data).decode()  # noqa: E731
    image, pdf, notes = message_blocks({"attachments": [
        {"type": "image", "data": "AA==", "mime": "image/jpeg", "name": "a.png"},
        {"type": "pdf_text", "data": "text", "raw_path": str(original), "raw_mime": "application/pdf", "name": "paper.pdf"},
        {"type": "unknown", "data": encode("olá".encode()), "mime": "text/plain", "name": "notes.txt"},
    ]})
    assert (image.type, pdf.type, pdf.uri) == ("image", "resource_link", original.resolve().as_uri())
    assert notes.resource.text == "olá"
    with pytest.raises(AcpError, match="'x.bin' cannot be sent"):
        message_blocks({"attachments": [{"type": "unknown", "data": encode(b"\xff\xfe\x00"), "name": "x.bin"}]})


def test_the_hooks_of_the_plugin_stay_out_of_the_chat(monkeypatch):
    monkeypatch.setattr(agent_hook, "read_call", lambda *_: pytest.fail("the chat has its own checkpoints"))
    assert agent_hook.run("claude", "turn-start", {}, {agent_chat.IN_CHAT: "1"}) == 0


# ─── The server ──────────────────────────────────────────────────────────────

def server_with_responses():
    from opalabot.ide_server import AsyncHTTPServer

    server = AsyncHTTPServer()
    server.responses = []
    server.send_response = lambda _w, status, body, content_type="text/plain": server.responses.append(
        (status, json.loads(body.decode("utf-8"))))
    return server


async def request(server, method, path, query=None, **data):
    writer = MagicMock(drain=AsyncMock())
    writer.sent = b""
    writer.write = lambda chunk: setattr(writer, "sent", writer.sent + chunk)
    await server.route_api(method, path, query or {}, {}, json.dumps(data).encode(), writer)
    return server.responses.pop() if server.responses else writer.sent.decode("utf-8")


def test_off_nothing_external_is_built_and_no_request_reaches_the_built_in_store(monkeypatch):
    from opalabot import project as project_module

    monkeypatch.setattr(external_chats, "is_enabled", lambda: False)
    monkeypatch.setattr(project_module, "ProjectStore", lambda *a, **k: pytest.fail("the built-in store was asked"))

    async def scenario():
        server = server_with_responses()
        for method, path in (("POST", "/api/chat/delete"), ("POST", "/api/chat/rename"),
                             ("POST", "/api/chat/truncate"), ("POST", "/api/opalabot/message")):
            status, answer = await request(server, method, path, project_name="p", chat_id=CHAT, new_name="x")
            assert (status, answer["reason"]) == (409, "external_chats_off")
        assert (await request(server, "GET", "/api/external-chats/list"))[0] == 409
        assert (await request(server, "GET", "/api/external-chats/setup"))[0] == 409
        assert await request(server, "GET", "/api/external-chats/settings") == (200, {"enabled": False})
        assert server._external_chats_instance._agents is None and server._agent_setup_instance is None

    asyncio.run(scenario())


def test_the_run_route_sends_each_chat_to_its_own_agent(monkeypatch, project):
    import opalabot.agent_stdin as stdin_mod

    built_in = []

    async def handle_run(data):
        built_in.append(data["chat_id"])

    monkeypatch.setattr(stdin_mod, "handle_run", handle_run)

    async def scenario():
        server = server_with_responses()
        chats = server._external_chats()
        chats._agents = {"claude": AgentChats(lambda: dict(os.environ), lambda path: (SCRIPTED, {}), label="Claude Code")}
        try:
            await request(server, "POST", "/api/opalabot/run", chat_id="3f1b", prompt="hi")
            assert built_in == ["3f1b"]
            sent = await request(server, "POST", "/api/opalabot/run", **message(project, "limit"))
            assert built_in == ["3f1b"] and "half an ans" in sent and "agent_response" in sent
            await asyncio.sleep(0)  # the callback that releases the turn
            assert server.active_agent_task is None
        finally:
            await chats.restart()

    asyncio.run(scenario())


def test_interrupting_a_turn_reports_it_once(project):
    async def scenario():
        server = server_with_responses()
        chats = server._external_chats()
        chats._agents = {"claude": AgentChats(lambda: dict(os.environ), lambda path: (SCRIPTED, {}), label="Claude Code")}
        try:
            running = asyncio.create_task(request(server, "POST", "/api/opalabot/run", **message(project, "wait")))
            async with asyncio.timeout(20):
                while not (chats.agents["claude"]._agent and chats.agents["claude"]._agent.running_session):
                    await asyncio.sleep(0.01)
                assert (await request(server, "POST", "/api/opalabot/interrupt"))[1]["success"]
                assert (await running).count('"cancelled"') == 1
        finally:
            await chats.restart()

    asyncio.run(scenario())


def test_the_agents_get_the_environment_opalabot_was_started_with(monkeypatch):
    """A key OpalaBot loaded for its own models would be billed in place of the user's plan."""
    import opalabot
    from opalabot.ide_server import _external_agent_env

    monkeypatch.setattr(opalabot, "STARTUP_ENVIRON", {"PATH": "p", "GEMINI_API_KEY": "the user's own"})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "loaded by opalabot")
    assert _external_agent_env() == {"PATH": "p", "GEMINI_API_KEY": "the user's own"}
