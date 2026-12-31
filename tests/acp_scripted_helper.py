"""The ACP agent `tests/test_external_worker.py` runs as a helper; HELPER_TURN names its turn."""

import asyncio
import json
import os
import sys

import acp
from acp import schema

TURN = os.environ["HELPER_TURN"]


def text(value):
    return schema.TextContentBlock(type="text", text=value)


class Agent:
    def on_connect(self, conn):
        self.conn = conn

    async def initialize(self, protocol_version, **_):
        return schema.InitializeResponse(protocol_version=protocol_version)

    def options(self):
        if "no-modes" in sys.argv:
            return []
        return [schema.SessionConfigOptionSelect(
            type="select", id="mode", category="mode", name="Mode", current_value=self.mode,
            options=[schema.SessionConfigSelectOption(value=v, name=v) for v in ("auto", "default", "plan")])]

    async def new_session(self, cwd, mcp_servers=None, **meta):
        self.cwd, self.meta, self.mode, self.stop = cwd, meta, "auto", asyncio.Event()
        return schema.NewSessionResponse(session_id="h1", config_options=self.options())

    async def set_config_option(self, config_id, session_id, value, **_):
        self.mode = value
        return schema.SetSessionConfigOptionResponse(config_options=self.options())

    async def cancel(self, session_id, **_):
        self.stop.set()

    async def update(self, update):
        await self.conn.session_update(session_id="h1", update=update)

    async def say(self, value):
        await self.update(schema.AgentMessageChunk(session_update="agent_message_chunk", content=text(value)))

    async def tool(self, ident, name, kind, status="completed", result="", path=None):
        await self.update(schema.ToolCallStart(
            session_update="tool_call", tool_call_id=ident, title=name, name=name, kind=kind, status=status,
            content=[schema.ContentToolCallContent(type="content", content=text(result))],
            locations=[schema.ToolCallLocation(path=path)] if path else None))

    async def ask(self, kind, title):
        await self.tool("c1", title, kind, "pending")
        answer = await self.conn.request_permission(
            session_id="h1", tool_call=schema.ToolCallUpdate(tool_call_id="c1", title=title),
            options=[schema.PermissionOption(option_id="ok", name="Yes", kind="allow_once"),
                     schema.PermissionOption(option_id="nope", name="No", kind="reject_once")])
        await self.say(answer.outcome.option_id)

    async def prompt(self, session_id, prompt, **_):
        if TURN == "report":
            await self.update(schema.AgentThoughtChunk(session_update="agent_thought_chunk", content=text("hmm")))
            await self.tool("c1", "read_file", "read", result="text")
            await self.tool("c2", "search", "search", "failed", "no index")
            await self.say(json.dumps({"prompt": prompt[0].text, "mode": self.mode, "meta": self.meta}))
        elif TURN.startswith("edit"):
            path = {"edit": "main.tex", "edit_scratch": ".opalabot/notes.md",
                    "edit_outside": os.path.join(os.path.dirname(self.cwd), "plan.md")}[TURN]
            await self.tool("c1", "write_file", "edit", path=os.path.join(self.cwd, path))
            if TURN == "edit":
                await self.stop.wait()
                return schema.PromptResponse(stop_reason="cancelled")
            await self.say("done")
        elif TURN == "ask_command":
            await self.ask("execute", "ls")
        elif TURN == "ask_edit":
            await self.ask("edit", "Write main.tex")
        elif TURN == "wait":
            await self.say("working")
            await self.stop.wait()
            return schema.PromptResponse(stop_reason="cancelled")
        return schema.PromptResponse(stop_reason="end_turn")


if __name__ == "__main__":
    asyncio.run(acp.run_agent(Agent(), use_unstable_protocol=True))
