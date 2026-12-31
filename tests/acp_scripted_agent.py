"""An ACP agent whose turns are written here: `tests/test_acp_client.py` runs it as a process.

The text of a prompt names the turn to play.
"""

import asyncio
import os
import sys

import acp
from acp import schema

VERSION = int(os.environ.get("SCRIPTED_PROTOCOL", acp.PROTOCOL_VERSION))


def text(value):
    return schema.TextContentBlock(type="text", text=value)


def said(value, message_id=None):
    return schema.AgentMessageChunk(session_update="agent_message_chunk", content=text(value), message_id=message_id)


def options(current):
    return [schema.SessionConfigOptionSelect(
        type="select", id="model", category="model", name="Model", current_value=current,
        options=[schema.SessionConfigSelectOption(value=v, name=v.upper()) for v in ("small", "large")])]


ALL_ANSWERS = [("allow_once", "ok"), ("allow_always", "ok-all"), ("reject_once", "nope")]


class Agent:
    def __init__(self):
        self.stop = asyncio.Event()
        self.titles = {"s1": "Chat s1", "s2": "Chat s2"}

    def on_connect(self, conn):
        self.conn = conn

    async def initialize(self, protocol_version, client_capabilities=None, **_):
        if "crash-at-start" in sys.argv:
            print("no engine here", file=sys.stderr, flush=True)
            os._exit(3)
        self.client = client_capabilities
        return schema.InitializeResponse(
            protocol_version=VERSION,
            agent_capabilities=schema.AgentCapabilities(
                load_session=True, session_capabilities=schema.SessionCapabilities(
                    list=schema.SessionListCapabilities(), **({} if "old" in sys.argv else {
                        "title": schema.SessionTitleCapabilities(), "delete": schema.SessionDeleteCapabilities()}))),
            agent_info=schema.Implementation(name="scripted", version="9.9"))

    async def new_session(self, cwd, mcp_servers=None, **_):
        if cwd.endswith("forbidden"):
            raise acp.RequestError(-32602, "not in that folder")
        return schema.NewSessionResponse(session_id="s1", config_options=options("small"))

    async def load_session(self, cwd, session_id, **_):
        for number in range(30):
            await self.update(schema.UserMessageChunk(
                session_update="user_message_chunk", content=text(f"question {number}")))
            await self.update(said(f"answer {number}"))
        return schema.LoadSessionResponse(config_options=options("large"))

    async def list_sessions(self, cwd=None, cursor=None, **_):
        ident, following = ("s2", None) if cursor else ("s1", "page 2")
        return schema.ListSessionsResponse(next_cursor=following, sessions=[
            schema.SessionInfo(session_id=ident, cwd=cwd, title=self.titles[ident])] if ident in self.titles else [])

    async def set_session_title(self, session_id, title, **_):
        self.titles[session_id] = title[:20]
        return schema.SetSessionTitleResponse(title=title[:20])

    async def delete_session(self, session_id, **_):
        del self.titles[session_id]
        return schema.DeleteSessionResponse()

    async def set_config_option(self, config_id, session_id, value, **_):
        return schema.SetSessionConfigOptionResponse(config_options=options(value))

    async def update(self, update):
        await self.conn.session_update(session_id="s1", update=update)

    async def ask(self, answers=ALL_ANSWERS, **call):
        response = await self.conn.request_permission(
            session_id="s1", tool_call=schema.ToolCallUpdate(tool_call_id="c1", **call),
            options=[schema.PermissionOption(option_id=ident, name=ident, kind=kind) for kind, ident in answers])
        await self.update(said(getattr(response.outcome, "option_id", "dismissed")))

    async def prompt(self, session_id, prompt, **_):
        self.stop.clear()
        reason = await getattr(self, "turn_" + prompt[0].text.replace(" ", "_"))()
        return schema.PromptResponse(stop_reason=reason or "end_turn")

    async def cancel(self, session_id, **_):
        self.stop.set()

    # ── turns ──

    async def turn_everything(self):
        await self.update(schema.AgentThoughtChunk(session_update="agent_thought_chunk", content=text("hmm")))
        await self.update(schema.ToolCallStart(
            session_update="tool_call", tool_call_id="c1", title="read_file(main.tex)", name="read_file",
            kind="read", status="in_progress", raw_input={"path": "main.tex"},
            locations=[schema.ToolCallLocation(path="main.tex", line=4)]))
        done = schema.ToolCallProgress(
            session_update="tool_call_update", tool_call_id="c1", status="completed",
            content=[schema.ContentToolCallContent(type="content", content=text("the file"))])
        await self.update(done)
        await self.update(done)
        await self.update(schema.ToolCallStart(
            session_update="tool_call", tool_call_id="c2", title="Edit main.tex", kind="edit", status="failed",
            content=[schema.FileEditToolCallContent(type="diff", path="main.tex", old_text="a", new_text="b")]))
        await self.update(schema.AgentPlanUpdate(session_update="plan", entries=[
            schema.PlanEntry(content="write", status="pending", priority="medium")]))
        await self.update(schema.UsageUpdate(session_update="usage_update", used=10, size=100))
        await self.update(schema.AvailableCommandsUpdate(
            session_update="available_commands_update",
            available_commands=[schema.AvailableCommand(name="compact", description="Compact the chat")]))
        await self.update(schema.CurrentModeUpdate(session_update="current_mode_update", current_mode_id="x"))
        await self.update(said("Hel", "m1"))
        await self.update(said("lo", "m1"))
        await self.update(said("Bye", "m2"))
        await self.update(schema.SessionInfoUpdate(session_update="session_info_update", title="Greetings"))

    async def turn_tool_between_texts(self):
        await self.update(said("Looking."))
        await self.update(schema.ToolCallStart(session_update="tool_call", tool_call_id="c1", title="search"))
        await self.update(said("Found it."))

    async def turn_ask(self):
        await self.ask(title="run_command(ls)", kind="execute")

    async def turn_ask_to_edit(self):
        path = os.path.join(os.sep, "p", "sub", "main.tex")
        await self.ask(title="File ../p/sub/main.tex", kind="edit", content=[
            schema.FileEditToolCallContent(type="diff", path=path, old_text="in radians", new_text="in rad"),
            schema.FileEditToolCallContent(type="diff", path=path, old_text="b", new_text="")])

    async def turn_ask_without_refusal(self):
        await self.ask([("allow_once", "ok")], title="run_command(ls)")

    async def turn_plan(self):
        await self.ask(title="Review the plan", kind="switch_mode",
                       content=[schema.ContentToolCallContent(type="content", content=text("# Plan"))])

    async def turn_limit(self):
        await self.update(said("half an ans"))
        return "max_tokens"

    async def turn_wait(self):
        await self.update(said("working"))
        await self.stop.wait()
        return "cancelled"

    async def turn_ask_and_wait(self):
        await self.ask(title="run_command(ls)")
        await self.stop.wait()
        return "cancelled"

    async def turn_edit_main(self):
        """Writes on the disk, as the agents of the chat do."""
        with open(os.path.join(os.environ["SCRIPTED_PROJECT"], "main.tex"), "a", encoding="utf-8") as file:
            file.write("added\n")

    async def turn_client(self):
        await self.update(said(f"read={self.client.fs.read_text_file} write={self.client.fs.write_text_file}"))

    async def turn_deaf(self):
        await self.update(said("la la la"))
        await asyncio.sleep(600)

    async def turn_crash(self):
        await self.update(said("so far"))
        print("engine on fire", file=sys.stderr, flush=True)
        os._exit(7)

    async def turn_refused(self):
        raise acp.RequestError(-32600, "No model is set")

    async def turn_long(self):
        await self.update(said("x" * 300_000))


if __name__ == "__main__":
    asyncio.run(acp.run_agent(Agent(), use_unstable_protocol=True))
