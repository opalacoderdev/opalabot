"""Claude Code or Antigravity CLI as the helper that `run_skill` starts.

A project may name one of them as its worker (``worker_agent``, project settings). The
main agent stays OpalaBot's own: it delegates with `run_skill` as always, and
`ExternalHelper` answers in place of the ``LLMAgentBlock``: ``AgentInput`` in,
``AgentOutput`` out. docs/specs/external_chats.md, "As the project's worker".

* **One process and one session per run**, ended with it. The window's chats of the same
  agent have a process of their own, so a helper never waits for one of their turns.
* **A helper changes no project file.** Claude Code runs without its editing tools.
  Antigravity CLI has no such switch: its default mode may write files without asking, and
  its plan mode answers with a plan to approve instead of a report (measured with 1.6.4).
  It is told not to, in its system prompt and again after the request; an edit of the
  project it reports all the same stops the run, which then fails and names the file.
  The edit is not undone here: the checkpoint of the helper holds it.
* **What the agent asks is asked of the user**, with the agent's own choices. A request
  to change a file is refused without asking, and so is any request nobody can answer.
* **A run that cannot start fails and says why.** It never runs on a catalog model instead.
* **The sessions are not chats.** Claude Code does not store them. Antigravity CLI stores
  every one, so their ids are kept (`helper_sessions`) and left out of the chat list.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agenticblocks.blocks.llm.agent import AgentInput, AgentOutput, ToolCallRecord

from .agent_clis import AGENT_CLIS, AgentCliError, chat_agent_search_path

_log = logging.getLogger(__name__)

#: ACP's kinds of tool that change files.
_CHANGES = {"edit", "delete", "move"}

#: The session mode each agent works in as a helper.
_MODES = {"claude": "default", "antigravity": "default"}

#: The rule an agent without a lock must not lose sight of, after the request.
_REMINDER = (
    "\n\n[OpalaBot] You are a helper: do not create, change, move or delete any file of the project, even "
    "if the request above asks for it. Report what should be written instead; the main agent writes it."
)

#: Whether the agent reads image files with its own tools.
SEES_IMAGES = {"claude": True, "antigravity": False}

#: Claude Code's tools that write files.
_CLAUDE_EDIT_TOOLS = ["Edit", "MultiEdit", "Write", "NotebookEdit"]

#: How many sessions are remembered; the oldest are forgotten first.
_SESSIONS_KEPT = 1000


class ExternalWorkerError(RuntimeError):
    """The external agent did not do the helper's job; the message says why."""


def worker_agent_for(project, skill_meta: dict | None = None) -> str:
    """The external agent a helper runs on, or "" for a catalog model.

    The project's setting yields to a more specific choice: a model the skill names, or
    a worker model picked for this chat.
    """
    named = str((skill_meta or {}).get("model") or "").strip()
    if named and named not in ("worker", "alternative"):
        return ""
    if str(getattr(project, "chat_worker_model", "") or "").strip():
        return ""
    return str(getattr(project, "worker_agent", "") or "").strip()


def agent_label(agent: str) -> str:
    return AGENT_CLIS[agent].label if agent in AGENT_CLIS else agent


def helper_system_prompt(skill_name: str, body: str, project_path: str, skill_dir: str, hints: str = "") -> str:
    return (
        f"You are a helper of OpalaBot carrying out its '{skill_name}' skill. OpalaBot's main agent "
        "gave you one auxiliary job and receives only your last message.\n\n"
        f"# Skill\n{body}\n\n"
        "# Rules\n"
        "- The skill may name OpalaBot's tools (read_file, search_code, web_search, run_command and "
        "others). You do not have them: use your own equivalent tools. If the job needs one you have "
        "no equivalent for, say so in the report.\n"
        "- Never create, change, move or delete a file of the project, not even when the request asks "
        "for it: describe the change in your report instead. The main agent makes every change.\n"
        "- Do the job now and do not ask questions. Write no plan for approval: your report is the "
        "whole deliverable.\n"
        "- Finish with one report in normal text that answers the request in full, with the source of "
        "each finding (file:line or URL) and what you could not determine.\n\n"
        f"The project directory is: {project_path}\n"
        f"The skill directory is: {skill_dir}\n{hints}"
    )


# ─── Sessions that are not chats ─────────────────────────────────────────────

def _sessions_path() -> Path:
    from .config import get_opalabot_home

    return Path(get_opalabot_home()) / "agent" / "helper_sessions.json"


def helper_sessions(agent: str) -> set[str]:
    try:
        stored = json.loads(_sessions_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError):
        _log.warning("The list of helper sessions could not be read", exc_info=True)
        return set()
    return {entry[1] for entry in stored if entry[0] == agent}


def _remember_session(agent: str, session: str) -> None:
    from .atomic_file import write_text_atomic

    path = _sessions_path()
    try:
        stored = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except ValueError:
        stored = []
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, json.dumps([*stored, [agent, session]][-_SESSIONS_KEPT:]))


# ─── A run ───────────────────────────────────────────────────────────────────

def _program(agent: str) -> tuple[list[str], dict[str, str]]:
    """What starts the agent, and its environment. Raises `AgentCliError`."""
    from . import antigravity_agent, claude_agent, external_chats
    from .agent_chat import IN_CHAT
    from .ide_server import _external_agent_env

    if agent not in _MODES:
        raise AgentCliError("unknown", f"'{agent}' is not an agent OpalaBot knows.")
    if not external_chats.is_enabled():
        raise AgentCliError("off", external_chats.OFF)
    path = chat_agent_search_path()
    command, needed = {"claude": claude_agent, "antigravity": antigravity_agent}[agent].command(path)
    return command, {**_external_agent_env(), **needed, "PATH": path, IN_CHAT: "1"}


def _session_meta(agent: str, system_prompt: str) -> dict:
    meta: dict[str, Any] = {"systemPrompt": {"append": system_prompt}}
    if agent == "claude":
        meta["claudeCode"] = {"options": {"disallowedTools": _CLAUDE_EDIT_TOOLS, "persistSession": False}}
    return meta


class ExternalHelper:
    """One helper run on an external agent, with the interface `run_skill` uses.

    *publish(event, payload)* takes ``stream_chunk`` and ``thought``; *on_tool(phase, call)*
    takes each tool call's ``"start"`` and ``"end"``.
    """

    def __init__(self, agent: str, *, project_path: str, system_prompt: str,
                 publish: Callable[[str, dict], None] | None = None,
                 on_tool: Callable[[str, dict], None] | None = None) -> None:
        self.agent = agent
        self.label = agent_label(agent)
        self._project = os.path.realpath(project_path)
        self._system_prompt = system_prompt
        self._publish = publish or (lambda _event, _payload: None)
        self._on_tool = on_tool or (lambda _phase, _call: None)
        self._process: Any = None
        self._session = ""
        self._answer = ""
        self._error = ""
        self._changed = ""
        self._cancelled = False
        self._calls: dict[str, dict] = {}
        self._records: list[ToolCallRecord] = []
        self._refused: list[str] = []
        self._tasks: dict[str, asyncio.Task] = {}

    async def run(self, input: AgentInput) -> AgentOutput:
        try:
            from acp import schema

            from .acp_client import AcpAgent, AcpError
        except ModuleNotFoundError as exc:
            if (exc.name or "").split(".")[0] != "acp":
                raise
            raise ExternalWorkerError("The Python package 'agent-client-protocol' is not installed.") from exc
        try:
            command, env = await asyncio.to_thread(_program, self.agent)
            self._process = AcpAgent(command, self._on_event, label=self.label, env=env, cwd=self._project)
            await self._process.start()
            self._session = await self._process.new_session(
                self._project, [], _session_meta(self.agent, self._system_prompt))
            if self.agent != "claude":
                await asyncio.to_thread(_remember_session, self.agent, self._session)
            await self._enter_mode()
            await self._process.prompt(self._session, [schema.TextContentBlock(type="text", text=input.prompt + _REMINDER)])
        except (AgentCliError, AcpError) as exc:
            raise ExternalWorkerError(str(exc)) from exc
        finally:
            tasks = list(self._tasks.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if self._process is not None:
                await self._process.close()
        if self._changed:
            raise ExternalWorkerError(
                f"{self.label} changed a file of the project, which a helper must not do, and was stopped: "
                f"{self._changed}. Check that file; the change is in this helper's checkpoint, in Review, "
                "when checkpoints are on.")
        if self._error:
            raise ExternalWorkerError(self._error)
        if self._cancelled:
            raise ExternalWorkerError(f"{self.label} ended the run before finishing.")
        if self._refused:
            # Antigravity CLI ends its turn at a refusal: what it had said until then
            # must not be read as a finished report.
            self._answer += (
                "\n\n[Permission refused in this run -- a recorded fact; the agent may have stopped there, "
                "with the report above unfinished]\n" + "\n".join(f"- {what}" for what in self._refused))
        return AgentOutput(response=self._answer, final_text=self._answer,
                           tool_calls_made=len(self._calls), tool_calls=self._records)

    async def _enter_mode(self) -> None:
        """The mode is what keeps the helper from acting alone: without it, no run."""
        mode = _MODES[self.agent]
        option = next((entry for entry in self._process.options(self._session) if entry["id"] == "mode"), None)
        if option is None or mode not in [choice["value"] for choice in option.get("choices", [])]:
            raise ExternalWorkerError(f"This version of {self.label} does not offer the '{mode}' mode a helper needs.")
        options = await self._process.set_option(self._session, "mode", mode)
        if next((entry["value"] for entry in options if entry["id"] == "mode"), None) != mode:
            raise ExternalWorkerError(f"{self.label} did not enter the '{mode}' mode a helper needs.")

    # ── what the agent reports ──────────────────────────────────────────────

    def _on_event(self, _session: str, event: dict) -> None:
        kind = event["event"]
        if kind in ("stream_chunk", "thought"):
            self._publish(kind, {"content": event["content"]})
        elif kind in ("tool_call", "tool_result"):
            self._tool(event, ended=kind == "tool_result")
        elif kind == "agent_response":
            self._answer = event["response"]
        elif kind == "error":
            self._error = event["message"]
        elif kind == "cancelled":
            self._cancelled = True
        elif kind == "input_request":
            self._tasks[event["id"]] = asyncio.create_task(self._ask(event))
        elif kind == "input_request_closed":
            task = self._tasks.pop(event["id"], None)
            if task is not None and not task.done() and task is not asyncio.current_task():
                task.cancel()

    def _tool(self, event: dict, *, ended: bool) -> None:
        call = self._calls.setdefault(event["call_id"], {
            "id": event["call_id"], "index": len(self._calls) + 1, "arguments": {}})
        call.update(tool=event["tool"], kind=event["kind"], arguments=event.get("arguments") or call["arguments"])
        if not ended:
            self._on_tool("start", call)
            return
        call["ok"] = not event["is_error"]
        self._records.append(ToolCallRecord(
            index=call["index"], tool=call["tool"], ok=call["ok"],
            error="" if call["ok"] else str(event.get("result") or "the tool failed")))
        self._on_tool("end", call)
        if call["ok"] and call["kind"] in _CHANGES and not self._changed:
            self._changed = self._project_file(event, call)
            if self._changed:
                self._tasks["stop"] = asyncio.create_task(self._process.cancel(self._session))

    def _project_file(self, event: dict, call: dict) -> str:
        """The project file a finished edit names, or "" when it names none of them."""
        named = [place["path"] for place in event.get("locations") or []]
        named += [diff["path"] for diff in event.get("diffs") or []]
        named += [value for value in call["arguments"].values() if isinstance(value, str) and os.path.isabs(value)]
        scratch = os.path.join(self._project, ".opalabot")
        for path in named:
            full = os.path.realpath(os.path.join(self._project, path))
            if _inside(full, self._project) and not _inside(full, scratch):
                return os.path.relpath(full, self._project)
        return ""

    async def _ask(self, event: dict) -> None:
        from .agent_stdin import UnattendedTurnError, request_user_input

        value = "no"
        known = self._calls.get(event["call_id"], {})
        if known.get("kind") not in _CHANGES and not event["diffs"] and "markdown_content" not in event:
            try:
                value = await request_user_input(
                    f"{self.label}: {event['prompt']}", options=event["options"], default="no", agent=self.label,
                    extra={name: event[name] for name in ("choices", "diffs", "arguments", "locations", "kind", "note", "changes")})
            except asyncio.CancelledError:
                raise
            except (asyncio.TimeoutError, UnattendedTurnError):
                pass
            except Exception:
                _log.exception("The question of %s could not be asked", self.label)
        if value not in event["options"]:
            value = "no"
        if value in ("no", "never"):
            self._refused.append(" ".join(event["prompt"].split())[:300])
        self._process.answer(event["id"], value)


def _inside(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(folder)]) == os.path.normcase(folder)
    except ValueError:  # another drive
        return False
