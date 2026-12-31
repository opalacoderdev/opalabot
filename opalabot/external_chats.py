"""Claude Code and Antigravity CLI as agents of the chat (docs/specs/external_chats.md).

`ExternalChats` stands beside the built-in agent and touches none of its chats:

* **Off by default** (``external_chats_enabled``). Off, no agent program is looked for or
  started, and the ACP package is not even imported.
* **A chat says who answers it.** The id the window sees is ``ext:<agent>:<session>``, so a
  request for an external chat is recognized without a lookup and can never fall through
  to the built-in store, which knows nothing about it.
* **What an external agent cannot do is refused**, with the reason: `handle` answers every
  request that names an external chat, and the ones it does not support get a 409.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable

from .agent_clis import AGENT_CLIS, AgentCliError

PREFIX = "ext:"

#: The sign-in of each program, by its own command.
SIGN_IN = {"claude": ["auth", "login"], "antigravity": ["login"]}


def is_enabled() -> bool:
    from .ui_settings import load_ui_settings

    return load_ui_settings().get("external_chats_enabled") is True


def set_enabled(enabled: bool) -> None:
    from .ui_settings import save_ui_settings

    save_ui_settings({"external_chats_enabled": enabled})


def is_external(chat_id) -> bool:
    return isinstance(chat_id, str) and chat_id.startswith(PREFIX)


def make_id(agent: str, session: str) -> str:
    return f"{PREFIX}{agent}:{session}"


def split_id(chat_id: str) -> tuple[str, str]:
    """``(agent, session)`` of an external chat id; `ValueError` for anything else."""
    prefix, agent, session = (chat_id.split(":", 2) + ["", ""])[:3]
    if f"{prefix}:" != PREFIX or agent not in AGENT_CLIS or not session:
        raise ValueError(f"'{chat_id}' is not the id of a chat of an external agent.")
    return agent, session


def named_chat(query: dict, data) -> str:
    """The external chat a request is about, or an empty string."""
    fields = data if isinstance(data, dict) else {}
    for name in ("chat_id", "source_chat_id"):
        value = fields.get(name) or (query.get(name) or [""])[0]
        if is_external(value):
            return value
    return ""


class ExternalChats:
    """The external chats of every project, over one `agent_chat.AgentChats` per agent."""

    def __init__(self, environment: Callable[[], dict[str, str]],
                 project_folder: Callable[[str], str]) -> None:
        self._environment = environment
        self._project_folder = project_folder
        self._agents: dict | None = None

    @property
    def agents(self) -> dict:
        """Built at the first use, which is what imports the ACP package."""
        if self._agents is None:
            try:
                from . import antigravity_agent, claude_agent
                from .agent_chat import AgentChats
            except ModuleNotFoundError as exc:
                if (exc.name or "").split(".")[0] != "acp":
                    raise
                raise AgentCliError(
                    "no_acp", "The Python package 'agent-client-protocol' is not installed. Run "
                              "`pip install -r requirements.txt` in OpalaBot's environment and restart it.") from exc
            self._agents = {
                "claude": AgentChats(self._environment, claude_agent.command, label=AGENT_CLIS["claude"].label),
                "antigravity": AgentChats(
                    self._environment, antigravity_agent.command, label=AGENT_CLIS["antigravity"].label),
            }
        return self._agents

    def _offered(self) -> list[str]:
        """Claude Code is there once the user had its adapter installed; Antigravity CLI, when found."""
        from . import claude_agent

        return [agent for agent in self.agents if agent != "claude" or claude_agent.installed()]

    def _describe(self, agent: str) -> dict:
        chats = self.agents[agent]
        return {"id": agent, "label": chats.label, **chats.abilities}

    # ── chats ───────────────────────────────────────────────────────────────

    async def list_chats(self, cwd: str) -> dict:
        """The chats of every agent. One that fails is reported beside the others' chats."""
        from .acp_client import AcpError

        offered = self._offered()
        answers = await asyncio.gather(*(self.agents[agent].list_chats(cwd) for agent in offered),
                                       return_exceptions=True)
        from .external_worker import helper_sessions

        chats, agents, problems = [], [], []
        for agent, answer in zip(offered, answers):
            if isinstance(answer, (AgentCliError, AcpError)):
                code = getattr(answer, "code", "")
                if code != "not_found":
                    problems.append({**self._describe(agent), "error": str(answer), "code": code})
                continue
            if isinstance(answer, BaseException):
                raise answer
            agents.append(self._describe(agent))
            helpers = await asyncio.to_thread(helper_sessions, agent)
            chats += [{**chat, "id": make_id(agent, chat["id"]), "agent": agent}
                      for chat in answer if chat["id"] not in helpers]
        return {"chats": chats, "agents": agents, "problems": problems}

    async def create_chat(self, cwd: str, agent: str) -> dict:
        if agent not in self._offered():
            raise AgentCliError("not_installed", f"The agent '{agent}' is not set up. Open Settings > External agents in the chat.")
        chat = await self.agents[agent].create_chat(cwd)
        return {**chat, "id": make_id(agent, chat["id"]), "agent": agent}

    # ── a turn ──────────────────────────────────────────────────────────────

    async def run(self, data: dict, emit: Callable[[dict], None]) -> None:
        """One message of an external chat as a turn; the events carry the window's id."""
        if not is_enabled():
            raise AgentCliError("off", OFF)
        window_id = data["chat_id"]
        agent, session = split_id(window_id)

        def translated(event: dict) -> None:
            emit({**event, "chat_id": window_id} if "chat_id" in event else event)

        await self.agents[agent].run({**data, "chat_id": session}, translated)

    def answer(self, request_id: str, value: str) -> bool:
        return any(chats.answer(request_id, value) for chats in (self._agents or {}).values())

    @property
    def busy(self) -> bool:
        return any(chats.busy for chats in (self._agents or {}).values())

    async def restart(self) -> bool:
        """End the agent processes, to be started again as they are now; False while one runs a turn."""
        if self.busy:
            return False
        return all(await asyncio.gather(*(chats.restart() for chats in (self._agents or {}).values())))

    # ── requests that name an external chat ─────────────────────────────────

    async def handle(self, path: str, method: str, query: dict, data: dict, chat_id: str) -> tuple[int, dict]:
        """``(status, payload)`` for a request about *chat_id*, whatever it asks."""
        if not is_enabled():
            return 409, {"error": OFF, "reason": "external_chats_off"}
        try:
            agent, session = split_id(chat_id)
        except ValueError as exc:
            return 400, {"error": str(exc)}

        name = str(data.get("project_name") or (query.get("project_name") or [""])[0] or "")

        def folder() -> str:
            found = self._project_folder(name)
            if not found:
                raise _NoProject
            return found

        async def answer() -> dict | None:
            chats = self.agents[agent]
            if (method, path) == ("GET", "/api/chat/history"):
                found = await chats.history(session, folder())
                return {**found, "chat_id": chat_id, "activity": [], "thought_windows": []}
            if (method, path) == ("GET", "/api/chat/context-usage"):
                return {"chat_id": chat_id, **chats.context(session)}
            if (method, path) == ("GET", "/api/opalabot/slash-commands"):
                return {"commands": await chats.commands(session)}
            if (method, path) == ("POST", "/api/external-chats/option"):
                return {"options": await chats.set_option(
                    session, folder(), str(data.get("option_id") or ""), data.get("value"))}
            if (method, path) == ("POST", "/api/chat/rename"):
                renamed = await chats.rename_chat(session, str(data.get("new_name") or ""))
                return {"status": "ok", "name": renamed["name"]}
            if (method, path) == ("POST", "/api/chat/delete"):
                await chats.delete_chat(session)
                return {"status": "ok"}
            if (method, path) == ("POST", "/api/chat/auto-title"):
                return {**await chats.title(session), "chat_id": chat_id}
            return None

        status, payload = await self._answered(answer)
        if payload is None:
            return 409, {"reason": "external_chat", "error": (
                f"This chat belongs to {AGENT_CLIS[agent].label}, which keeps it itself. "
                "This action exists only in the chats of OpalaBot's own agent.")}
        return status, payload

    async def handle_general(self, action: str, method: str, query: dict, data: dict) -> tuple[int, dict]:
        """``/api/external-chats/<action>`` that names no chat: the setting, the list, a new chat."""
        if action == "settings":
            if method == "POST":
                enabled = data.get("enabled")
                if not isinstance(enabled, bool):
                    return 400, {"error": "enabled must be true or false"}
                if not enabled and not await self.restart():
                    return 409, {"error": "Wait for the agent's turn to end, or stop it, and try again.",
                                 "reason": "turn_active"}
                await asyncio.to_thread(set_enabled, enabled)
            return 200, {"enabled": is_enabled()}
        if not is_enabled():
            return 409, {"error": OFF, "reason": "external_chats_off"}
        name = str(data.get("project_name") or (query.get("project_name") or [""])[0] or "")

        async def answer() -> dict | None:
            if (action, method) not in (("list", "GET"), ("create", "POST")):
                return None
            cwd = self._project_folder(name)
            if not cwd or not os.path.isdir(cwd):
                raise _NoProject
            if action == "list":
                return await self.list_chats(cwd)
            return await self.create_chat(cwd, str(data.get("agent") or ""))

        status, payload = await self._answered(answer)
        return (404, {"error": "Not found"}) if payload is None else (status, payload)

    @staticmethod
    async def _answered(answer) -> tuple[int, dict | None]:
        try:
            return 200, await answer()
        except _NoProject:
            return 404, {"error": "project not found"}
        except AgentCliError as exc:
            return 503, {"error": str(exc), "reason": exc.code}
        except Exception as exc:
            from .acp_client import AcpError

            if not isinstance(exc, AcpError):
                raise
            return 502, {"error": str(exc), "reason": getattr(exc, "code", "") or "agent_error"}


class _NoProject(Exception):
    pass


OFF = "The chats of external agents are turned off. Turn them on in Settings > External agents in the chat."
