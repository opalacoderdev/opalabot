"""The chats of a project held by one agent CLI (docs/specs/external_chats.md).

`AgentChats` answers the chat requests of the window -- list, create, history, run,
options, commands, title -- with an `acp_client.AcpAgent`. The chats, their messages
and their settings belong to the CLI; what is kept here is only what a page needs
again while the process lives.

* **One process per agent**, started at the first request and again after it was
  lost. It runs one turn at a time, as the window does.
* **The window's tools** (`opalabot mcp`) are given to a chat's session when
  external agent access is on: they work only through it.
* **What the user is looking at** goes with a message as one embedded resource
  under a URI of the window's own, taken off again when the chat is reopened.
* **The agent reads and writes the disk**, so the window saves before a message.
* **The turn's checkpoint** is taken here, around the turn.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from acp import schema

from .acp_client import AcpAgent, AcpError
from .agent_clis import chat_agent_search_path

_log = logging.getLogger(__name__)

#: How long the title of a chat may take after its first answer.
TITLE_TIMEOUT = 90.0

CONTEXT_URI = "opalabot://editor"

#: Set for the agent of the chat. Its turns get their checkpoint here, so the hooks of
#: this window's plugin in it (`agent_hook`) must not open another.
IN_CHAT = "OPALABOT_CHAT"
_CONTEXT = re.compile(
    rf"\s*\[Content of {re.escape(CONTEXT_URI)}\]\n.*?\n\[End of {re.escape(CONTEXT_URI)}\]\s*\Z", re.DOTALL)


#: The same, as Claude Code's adapter stores it: the URI in the text, the content after it.
_CONTEXT_TAG = re.compile(
    rf"\s*<context ref=\"{re.escape(CONTEXT_URI)}\">\n.*?\n</context>\s*\Z", re.DOTALL)
_CONTEXT_NAME = re.compile(rf"\s*{re.escape(CONTEXT_URI)}(?=\s*(?:\n<context ref=|\Z))")


def editor_context(data: dict) -> str:
    """What the window shows, as text for the agent; empty when it shows no file."""
    current = str(data.get("current_file") or "").strip()
    lines = []
    if current:
        lines.append(f"File in the editor: {current}")
    others = [str(path) for path in data.get("open_files") or [] if path and path != current]
    if others:
        lines.append(f"Other open files: {', '.join(others)}")
    selection = str(data.get("selected_text") or "")
    if selection.strip():
        lines.append(f"Text selected in {current or 'the editor'}:\n{selection}")
    return "\n".join(lines)


def without_context(text: str) -> str:
    """A stored message as the user wrote it."""
    tagless = _CONTEXT_TAG.sub("", text)
    if tagless != text:
        return _CONTEXT_NAME.sub("", tagless, count=1)
    return _CONTEXT.sub("", text)


def _attachment_block(attachment: dict):
    name = str(attachment.get("name") or "attachment")
    mime = attachment.get("mime") or "application/octet-stream"
    content = attachment.get("data") or ""
    if attachment.get("type") == "image":
        return schema.ImageContentBlock(type="image", data=content, mime_type=mime)
    original = attachment.get("raw_path")
    if original and os.path.isfile(original):
        return schema.ResourceContentBlock(
            type="resource_link", uri=Path(original).resolve().as_uri(), name=name,
            mime_type=attachment.get("raw_mime") or mime)
    if attachment.get("type") == "unknown":
        try:
            content = base64.b64decode(content).decode("utf-8")
        except ValueError:
            raise AcpError(f"'{name}' cannot be sent: it is neither text, an image nor a document.") from None
    return schema.EmbeddedResourceContentBlock(
        type="resource", resource=schema.TextResourceContents(uri=name, text=content, mime_type="text/plain"))


def message_blocks(data: dict) -> list:
    """A message of the chat as ACP content. A ``/command`` goes alone, as the CLI asks."""
    text = str(data.get("prompt") or "")
    blocks = [schema.TextContentBlock(type="text", text=text)] if text else []
    blocks += [_attachment_block(attachment) for attachment in data.get("attachments") or []]
    context = "" if text.startswith("/") else editor_context(data)
    if context:
        blocks.append(schema.EmbeddedResourceContentBlock(
            type="resource", resource=schema.TextResourceContents(
                uri=CONTEXT_URI, text=context, mime_type="text/plain")))
    return blocks


def _chosen(option: dict) -> str:
    """The name of a selector's value, as the chat shows it."""
    return next((choice["name"] for choice in option.get("choices", []) if choice["value"] == option["value"]),
                str(option["value"]))


# ─── The chats ───────────────────────────────────────────────────────────────

@dataclass
class _Chat:
    cwd: str
    #: The process that has the session open, and whether it holds the window's tools.
    agent: AcpAgent | None = None
    has_tools: bool = False
    messages: list[dict] = field(default_factory=list)
    options: list[dict] = field(default_factory=list)
    commands: list[dict] = field(default_factory=list)
    usage: dict | None = None
    title: str = ""
    #: Set when the title arrives; None for a chat that already had one.
    titled: asyncio.Event | None = None


class AgentChats:
    """The chats of every project the window opens, over one agent process.

    *command* gives, for the ``PATH`` of the user's shell, what starts the agent and
    the variables it needs besides *environment*; it raises `AgentCliError`.
    """

    def __init__(self, environment: Callable[[], dict[str, str]],
                 command: Callable[[str], tuple[list[str], dict[str, str]]], *,
                 label: str) -> None:
        self.label = label
        self._environment = environment
        self._command = command
        self._agent: AcpAgent | None = None
        self._starting = asyncio.Lock()
        self._chats: dict[str, _Chat] = {}
        self._sinks: dict[str, Callable[[dict], None]] = {}
        #: What `restart` waits for: the requests being answered, and the turns.
        self._requests: set[asyncio.Task] = set()
        self._turns = 0

    async def _ready(self) -> AcpAgent:
        async with self._starting:
            if self._agent is not None and self._agent.alive:
                return self._agent
            if self._agent is not None:
                await self._agent.close()
                self._agent = None
            command, env = await self._program()
            agent = AcpAgent(command, self._on_event, label=self.label, env=env)
            await agent.start()
            self._agent = agent
            return agent

    async def _program(self) -> tuple[list[str], dict[str, str]]:
        # The user's shell decides where the CLI and its own tools are found.
        path = await asyncio.to_thread(chat_agent_search_path)
        command, needed = await asyncio.to_thread(self._command, path)
        return command, {**self._environment(), **needed, "PATH": path, IN_CHAT: "1"}

    @property
    def busy(self) -> bool:
        return self._turns > 0

    async def close(self) -> None:
        if self._agent is not None:
            await self._agent.close()

    async def restart(self) -> bool:
        """End the process, so that the next request starts the program as it is now.

        False, and nothing ends, while a turn runs. A request that is being
        answered is let finish: its process ends after it.
        """
        async with self._starting:
            if self._turns:
                return False
            old, self._agent = self._agent, None
        earlier = {task for task in self._requests if task is not asyncio.current_task()}
        if earlier:
            await asyncio.wait(earlier)
        if old is not None:
            await old.close()
        return True

    # ── what the agent reports ──────────────────────────────────────────────

    def _on_event(self, session_id: str, event: dict) -> None:
        chat = self._chats.get(session_id)
        kind = event["event"]
        if chat is not None:
            if kind == "config_options":
                chat.options = event["options"]
            elif kind == "available_commands":
                chat.commands = event["commands"]
            elif kind == "token_usage":
                chat.usage = {"prompt_tokens": event["prompt_tokens"], "context_window": event["context_window"],
                              "source": "provider"}
            elif kind == "session_title":
                chat.title = event["title"]
                if chat.titled is not None:
                    chat.titled.set()
        sink = self._sinks.get(session_id)
        if sink is not None:
            sink({**event, "chat_id": session_id})

    # ── sessions ────────────────────────────────────────────────────────────

    @staticmethod
    def _window_server(cwd: str) -> list:
        from . import external_access

        if not external_access.is_enabled():
            return []
        command = external_access.mcp_command()
        # The agent gives its tool servers a short list of variables. Without
        # this one, a window with its own data folder is not found.
        home = os.environ.get("OPALABOT_HOME")
        env = [schema.EnvVariable(name="OPALABOT_HOME", value=os.path.abspath(home))] if home else []
        return [schema.McpServerStdio(
            name="opalabot", command=command[0], args=[*command[1:], "--project", cwd], env=env)]

    async def _open(self, chat_id: str, cwd: str, *, for_turn: bool) -> _Chat:
        """The chat, open in the running process and with its messages read.

        A chat that holds the window's tools is not reopened to refresh what is
        shown: that would start a second copy of them.
        """
        agent = await self._ready()
        chat = self._chats.get(chat_id)
        running = agent.running_session == chat_id
        servers = self._window_server(cwd) if for_turn else []
        if chat is not None and chat.agent is agent and (running or chat.has_tools or (for_turn and not servers)):
            return chat
        if chat is not None and chat.agent is agent and chat.titled is not None and not chat.messages:
            return chat  # just started: there is nothing to read, and not every agent has stored it
        if chat is None:
            chat = self._chats[chat_id] = _Chat(cwd)
        messages = await agent.load_session(chat_id, cwd, servers)
        chat.agent, chat.has_tools = agent, bool(servers)
        chat.messages = [{**message, "content": without_context(message["content"])} for message in messages]
        chat.options = agent.options(chat_id)
        return chat

    async def list_chats(self, cwd: str) -> list[dict]:
        agent = await self._ready()
        chats = []
        for item in await agent.list_sessions(cwd):
            known = self._chats.get(item["id"])
            chats.append({
                "id": item["id"], "name": item["title"], "updated_at": item["updated_at"],
                "auto_title_pending": bool(known and known.titled and not known.titled.is_set()),
            })
        return chats

    async def create_chat(self, cwd: str) -> dict:
        agent = await self._ready()
        servers = self._window_server(cwd)
        chat_id = await agent.new_session(cwd, servers)
        self._chats[chat_id] = _Chat(
            cwd, agent=agent, has_tools=bool(servers), options=agent.options(chat_id), titled=asyncio.Event())
        name = next((chat["name"] for chat in await self.list_chats(cwd) if chat["id"] == chat_id), "")
        return {"id": chat_id, "name": name, "auto_title_pending": True, "options": agent.options(chat_id)}

    @property
    def abilities(self) -> dict:
        """What the running program can do with a chat; nothing while none runs."""
        agent = self._agent
        return {"can_rename": bool(agent and agent.can_rename), "can_delete": bool(agent and agent.can_delete)}

    async def rename_chat(self, chat_id: str, name: str) -> dict:
        name = " ".join(name.split())
        if not name:
            raise AcpError("The name of the chat is empty.")
        agent = await self._ready()
        name = await agent.rename_session(chat_id, name)
        chat = self._chats.get(chat_id)
        if chat is not None:
            chat.title = name
            if chat.titled is not None:
                chat.titled.set()  # the user's name is the title it was waiting for
        return {"id": chat_id, "name": name}

    async def delete_chat(self, chat_id: str) -> dict:
        agent = await self._ready()
        await agent.delete_session(chat_id)
        self._chats.pop(chat_id, None)
        return {"id": chat_id}

    async def history(self, chat_id: str, cwd: str) -> dict:
        chat = await self._open(chat_id, cwd, for_turn=False)
        return {"chat_id": chat_id, "history": chat.messages, "options": chat.options, **self._context(chat)}

    @staticmethod
    def _context(chat: _Chat | None) -> dict:
        usage = chat.usage if chat else None
        return {"context_usage": usage, "context_window": usage["context_window"] if usage else 0}

    def context(self, chat_id: str) -> dict:
        return self._context(self._chats.get(chat_id))

    async def commands(self, chat_id: str) -> list[dict]:
        chat = self._chats.get(chat_id)
        return [{"name": f"/{command['name']}", "description": command["description"],
                 "usage": command["hint"], "kind": "command"} for command in (chat.commands if chat else [])]

    async def set_option(self, chat_id: str, cwd: str, option_id: str, value) -> list[dict]:
        chat = await self._open(chat_id, cwd, for_turn=False)
        return await chat.agent.set_option(chat_id, option_id, value)

    async def title(self, chat_id: str) -> dict:
        """The title the CLI gives a new chat, which comes after its first answer."""
        chat = self._chats.get(chat_id)
        if chat is None or chat.titled is None:
            return {"renamed": False, "reason": "not_pending", "auto_title_pending": False}
        try:
            await asyncio.wait_for(chat.titled.wait(), TITLE_TIMEOUT)
        except asyncio.TimeoutError:
            return {"renamed": False, "reason": "timeout", "auto_title_pending": True}
        return {"renamed": True, "name": chat.title, "auto_title_pending": False}

    def answer(self, request_id: str, value: str) -> bool:
        return self._agent is not None and self._agent.answer(request_id, value)

    # ── a turn ──────────────────────────────────────────────────────────────

    async def run(self, data: dict, emit: Callable[[dict], None]) -> None:
        self._turns += 1
        try:
            await self._run(data, emit)
        finally:
            self._turns -= 1

    async def _run(self, data: dict, emit: Callable[[dict], None]) -> None:
        """Run one message as a turn, reporting it to *emit*.

        Cancelling the call stops the agent's turn first, and the checkpoint is
        closed in every case.
        """
        from .config import get_git_strategy
        from .vcs import AsyncAgentTurnCheckpoint

        chat_id, cwd = str(data.get("chat_id") or ""), str(data.get("project_path") or "")
        if not chat_id or not cwd:
            raise AcpError("The message names no chat or no project folder.")
        blocks = message_blocks(data)
        if not blocks:
            raise AcpError("The message is empty.")
        chat = await self._open(chat_id, cwd, for_turn=True)
        said = {"role": "user", "content": str(data.get("display_prompt") or data.get("prompt") or "")}
        chat.messages.append(said)
        answer: list[str] = []

        def sink(event: dict) -> None:
            if event["event"] == "stream_chunk":
                answer.append(event["content"])
            emit(event)

        checkpoint = AsyncAgentTurnCheckpoint(cwd, self.label)
        self._sinks[chat_id] = sink
        try:
            if get_git_strategy().lower() != "none":
                await checkpoint.begin()
            await chat.agent.prompt(chat_id, blocks)
        finally:
            self._sinks.pop(chat_id, None)
            if answer:
                chat.messages.append({"role": "assistant", "content": "".join(answer)})
            if checkpoint.start_checkpoint:
                await self._close_checkpoint(checkpoint, emit)

    async def _close_checkpoint(self, checkpoint, emit: Callable[[dict], None]) -> None:
        from .i18n import _

        saved = False
        try:
            saved = await checkpoint.finalize()
        except Exception:
            _log.exception("The turn's checkpoint could not be closed")
        finally:
            saved = saved or bool(checkpoint.finalize_result)
            emit({"event": "checkpoint_finalized", "agent": self.label, "success": saved,
                  "changed_files": list(checkpoint.changed_files), "project_path": checkpoint.project_path})
            if not saved:
                emit({"event": "problem", "agent": self.label, "severity": "error",
                      "message": _("checkpoint_finalize_failed")})
