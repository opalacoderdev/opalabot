"""The window's side of the Agent Client Protocol (ACP v1): an agent CLI as a chat.

`AcpAgent` starts one agent process (``agy acp``, or Claude Code's adapter), opens
sessions in it and runs their turns. What the agent reports is turned into the events
the window's chat already handles (``App.jsx`` ``handleAgentEvent``). It is the mirror
of `opalabot.acp_agent`, which serves OpalaBot's own agent to an editor.
docs/specs/external_chats.md.

* **Events** go to one callback, ``emit(session_id, event)``, during a turn and
  outside it (a title or an option can change after the answer).
* **One turn per process.** A second one is refused with `AcpBusy`.
* **Permissions.** ``session/request_permission`` becomes an ``input_request``
  event answered with `AcpAgent.answer`. A question left without an answer when
  the turn is stopped is answered ``cancelled``, never allowed.
* **Files and terminals are not offered**: the agents work on the disk.
* **A lost process is an error the user sees**, with its exit code and the last
  lines of its log, and never a turn that waits forever.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import acp
from acp import schema
from acp.core import DEFAULT_STDIO_BUFFER_LIMIT_BYTES

from . import __version__
from .edit_preview import edit_preview

_log = logging.getLogger(__name__)

#: Starting an agent imports its whole engine, which is slow on a cold disk.
START_TIMEOUT = 90.0
#: How long a stopped turn may take to end before its process is ended instead.
CANCEL_TIMEOUT = 15.0
#: How long a process may take to leave by itself, and then after being asked to.
CLOSE_TIMEOUT = 5.0

#: How many of the last log lines are shown when the process is lost.
LOG_TAIL_LINES = 20

_AUTH_REQUIRED = -32000
_METHOD_NOT_FOUND = -32601

#: ACP's kinds of answer, as the values the window's approval dialog uses.
_ANSWER_OF_KIND = {
    "allow_once": "yes",
    "allow_always": "always",
    "reject_once": "no",
    "reject_always": "never",
}

_STOP_MESSAGES = {
    "max_tokens": "The agent stopped before finishing: the answer reached the model's output limit.",
    "max_turn_requests": "The agent stopped before finishing: the turn reached its limit of model requests.",
    "refusal": "The agent refused to continue this turn.",
}


class AcpError(RuntimeError):
    """The agent cannot do what was asked; the message says why."""


class AcpSignedOut(AcpError):
    """The agent wants its user signed in first."""

    code = "signed_out"


class AcpBusy(AcpError):
    """This process is already running a turn."""


def _is_reported(record: logging.LogRecord) -> bool:
    """False for a notification this window has no use for, which the SDK logs as a failure."""
    error = record.exc_info[1] if record.exc_info else None
    return not (isinstance(error, acp.RequestError) and error.code == _METHOD_NOT_FOUND
                and str(record.msg).startswith("Unhandled error while handling notification"))


logging.getLogger("acp.connection").addFilter(_is_reported)


# ─── ACP values as the window's ──────────────────────────────────────────────

def _content_text(block: Any) -> str:
    """The text of one content block; one that has none is named, not dropped."""
    kind = getattr(block, "type", "")
    if kind == "text":
        return block.text
    if kind == "resource_link":
        return f"[{block.name or block.uri}]({block.uri})"
    if kind == "resource":
        text = getattr(block.resource, "text", None)
        return text if text is not None else f"[{block.resource.uri}]"
    return f"[{kind or 'unknown'} content]"


def _tool_content(items: list | None) -> tuple[str, list[dict]]:
    """``(text, diffs)`` of a tool call's content."""
    texts, diffs = [], []
    for item in items or []:
        if item.type == "content":
            texts.append(_content_text(item.content))
        elif item.type == "diff":
            diffs.append({"path": item.path, "old_text": item.old_text, "new_text": item.new_text})
    return "\n".join(texts), diffs


def _locations(items: list | None) -> list[dict]:
    return [{"path": item.path, "line": item.line} for item in items or []]


def config_options(options: list | None) -> list[dict]:
    """Session config options as plain data for the chat's selectors."""
    result = []
    for option in options or []:
        entry = {
            "id": option.id, "name": option.name, "description": option.description or "",
            "category": option.category or "", "type": option.type, "value": option.current_value,
        }
        if option.type == "select":
            choices = []
            for item in option.options:
                group = getattr(item, "group", None)
                for choice in (item.options if group is not None else [item]):
                    choices.append({
                        "value": choice.value, "name": choice.name, "description": choice.description or "",
                        "group": item.name if group is not None else "",
                    })
            entry["choices"] = choices
        result.append(entry)
    return result


def _commands(commands: list) -> list[dict]:
    return [{
        "name": command.name, "description": command.description,
        "hint": command.input.root.hint if command.input else "",
    } for command in commands]


@dataclass
class _Session:
    cwd: str
    options: list[dict] = field(default_factory=list)
    #: Messages replayed while the session loads; None once it is open.
    replay: list[dict] | None = None
    # The running turn.
    text: str = ""
    message_id: str | None = None
    #: A tool was called since the last text: what comes next is a new paragraph.
    interrupted: bool = False
    tools: dict[str, dict] = field(default_factory=dict)


@dataclass
class _Question:
    session_id: str
    future: asyncio.Future
    option_ids: dict[str, str]
    plan: str | None


@dataclass
class _Turn:
    session_id: str
    cancelled: bool = False
    watchdog: asyncio.Task | None = None


# ─── The agent process ───────────────────────────────────────────────────────

class AcpAgent:
    """One agent process and its sessions. Used from one event loop."""

    def __init__(
        self,
        command: list[str],
        emit: Callable[[str, dict], None],
        *,
        label: str,
        env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> None:
        self._command = list(command)
        self._emit = emit
        self.label = label
        self._env = env
        self._cwd = cwd
        self._process: asyncio.subprocess.Process | None = None
        self._conn: acp.ClientSideConnection | None = None
        self._watchers: list[asyncio.Task] = []
        self._log_tail: deque[str] = deque(maxlen=LOG_TAIL_LINES)
        self._sessions: dict[str, _Session] = {}
        self._questions: dict[str, _Question] = {}
        self._turn: _Turn | None = None
        self.capabilities = schema.AgentCapabilities()
        self.version = ""

    # ── process ─────────────────────────────────────────────────────────────

    @property
    def alive(self) -> bool:
        return self._conn is not None and self._process is not None and self._process.returncode is None

    @property
    def running_session(self) -> str | None:
        return self._turn.session_id if self._turn else None

    async def start(self) -> None:
        """Start the process and agree on the protocol, or raise `AcpError`."""
        if self._process is not None:
            raise AcpError(f"{self.label} was already started.")
        options: dict[str, Any] = {}
        if sys.platform == "win32":
            options["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            # A group of its own, so that what it started can be ended with it.
            options["start_new_session"] = True
        try:
            self._process = await asyncio.create_subprocess_exec(
                *self._command, env=self._env, cwd=self._cwd, limit=DEFAULT_STDIO_BUFFER_LIMIT_BYTES,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options,
            )
        except OSError as exc:
            raise AcpError(f"{self.label} could not be started: {exc}") from exc
        self._conn = acp.connect_to_agent(_Client(self), self._process.stdin, self._process.stdout)
        log_reader = asyncio.create_task(self._read_log())
        self._watchers = [log_reader, asyncio.create_task(self._watch_exit(log_reader))]
        try:
            answer = await asyncio.wait_for(self._conn.initialize(
                protocol_version=acp.PROTOCOL_VERSION,
                client_capabilities=schema.ClientCapabilities(
                    fs=schema.FileSystemCapabilities(read_text_file=False, write_text_file=False),
                    terminal=False,
                ),
                client_info=schema.Implementation(name="opalabot", title="OpalaBot", version=__version__),
            ), START_TIMEOUT)
            if answer.protocol_version != acp.PROTOCOL_VERSION:
                raise AcpError(
                    f"{self.label} speaks version {answer.protocol_version} of the Agent Client Protocol; "
                    f"OpalaBot needs version {acp.PROTOCOL_VERSION}. Update the older of the two."
                )
        except BaseException as exc:
            failure = await self._failure(exc) if isinstance(exc, Exception) else exc
            await self.close()
            if failure is exc:
                raise
            raise failure from exc
        self.capabilities = answer.agent_capabilities or schema.AgentCapabilities()
        self.version = answer.agent_info.version if answer.agent_info else ""

    async def close(self) -> None:
        """End the process: by closing its input, then by asking, then by force."""
        process, conn = self._process, self._conn
        if process is None:
            return
        self._conn = None
        self._dismiss_questions()
        if conn is not None:
            await conn.close()
        if process.stdin is not None:
            process.stdin.close()
        if not await self._exits(process):
            _log.warning("%s did not leave when its input closed", self.label)
            self._signal(process, force=False)
            if not await self._exits(process):
                self._signal(process, force=True)
                await process.wait()
        current = asyncio.current_task()
        watchers = [task for task in self._watchers if task is not current]
        for task in watchers:
            task.cancel()
        await asyncio.gather(*watchers, return_exceptions=True)

    @staticmethod
    async def _exits(process) -> bool:
        try:
            await asyncio.wait_for(process.wait(), CLOSE_TIMEOUT)
        except asyncio.TimeoutError:
            return False
        return True

    @staticmethod
    def _signal(process, *, force: bool) -> None:
        try:
            if sys.platform == "win32":
                process.kill() if force else process.terminate()
            else:
                os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            pass

    async def _read_log(self) -> None:
        stream = self._process.stderr
        while True:
            try:
                line = await stream.readline()
            except ValueError:  # one line longer than the stream's limit
                continue
            if not line:
                return
            text = line.decode("utf-8", "replace").rstrip()
            if text:
                self._log_tail.append(text)
                _log.info("[%s] %s", self.label, text)

    async def _watch_exit(self, log_reader: asyncio.Task) -> None:
        """Release whatever waits for a process that is gone.

        Its output normally ends with it, which ends the connection; a child
        that inherited the output would keep it open.
        """
        await self._process.wait()
        await asyncio.wait({log_reader}, timeout=1)
        conn = self._conn
        if conn is not None:
            _log.warning("%s ended with code %s", self.label, self._process.returncode)
            self._dismiss_questions()
            await conn.close()

    async def _failure(self, exc: Exception) -> AcpError:
        """*exc*, from a request to the agent, as something the user can act on."""
        if isinstance(exc, AcpError):
            return exc
        if isinstance(exc, acp.RequestError):
            if exc.code == _AUTH_REQUIRED:
                return AcpSignedOut(f"{self.label} is not signed in. Sign in with the program itself, in a terminal, "
                                "or through Settings > External agents in the chat.")
            detail = exc.data.get("details") if isinstance(exc.data, dict) else None
            return AcpError(f"{exc}: {detail}" if detail else str(exc))
        if isinstance(exc, asyncio.TimeoutError):
            return AcpError(f"{self.label} did not answer within {START_TIMEOUT:.0f} s.{self._last_log()}")
        if isinstance(exc, ConnectionError):
            # The end of its output is seen just before the end of the process.
            await asyncio.wait(self._watchers[1:], timeout=2)
            code = self._process.returncode
            ended = f" (exit code {code})" if code is not None else ""
            return AcpError(f"{self.label} stopped unexpectedly{ended}.{self._last_log()}")
        return AcpError(f"{type(exc).__name__}: {exc}")

    def _last_log(self) -> str:
        return "\n\n" + "\n".join(self._log_tail) if self._log_tail else ""

    async def _request(self, make_request) -> Any:
        """Send one request, with its failure as `AcpError`."""
        if self._conn is None:
            raise AcpError(f"{self.label} is not running.")
        try:
            return await make_request(self._conn)
        except (acp.RequestError, ConnectionError) as exc:
            raise await self._failure(exc) from exc

    # ── sessions ────────────────────────────────────────────────────────────

    async def new_session(self, cwd: str, mcp_servers: list | None = None, meta: dict | None = None) -> str:
        """Start a session. *meta* is the request's ``_meta``: what only this agent understands."""
        answer = await self._request(lambda conn: conn.new_session(
            cwd=cwd, mcp_servers=mcp_servers or [], **(meta or {})))
        self._sessions[answer.session_id] = _Session(cwd)
        self._set_options(answer.session_id, answer.config_options)
        return answer.session_id

    async def load_session(self, session_id: str, cwd: str, mcp_servers: list | None = None) -> list[dict]:
        """Reopen a session; returns its messages, ``{"role", "content"}`` each."""
        if not self.capabilities.load_session:
            raise AcpError(f"{self.label} cannot reopen an earlier chat.")
        if self.running_session == session_id:
            raise AcpBusy("This chat is running a turn.")
        previous = self._sessions.get(session_id)
        session = self._sessions[session_id] = _Session(cwd, replay=[])
        try:
            answer = await self._request(lambda conn: conn.load_session(
                cwd=cwd, session_id=session_id, mcp_servers=mcp_servers or []))
        except BaseException:
            if previous is None:
                del self._sessions[session_id]
            else:
                self._sessions[session_id] = previous
            raise
        messages, session.replay, session.message_id = session.replay, None, None
        self._set_options(session_id, answer.config_options if answer else None)
        return messages

    async def list_sessions(self, cwd: str) -> list[dict]:
        capabilities = self.capabilities.session_capabilities
        if capabilities is None or capabilities.list is None:
            raise AcpError(f"{self.label} cannot list its chats.")
        sessions, cursor = [], None
        while True:
            answer = await self._request(lambda conn: conn.list_sessions(cwd=cwd, cursor=cursor))
            sessions += [{"id": item.session_id, "title": item.title or "", "updated_at": item.updated_at or ""}
                         for item in answer.sessions]
            if not answer.next_cursor or answer.next_cursor == cursor:
                return sessions
            cursor = answer.next_cursor

    @property
    def can_rename(self) -> bool:
        return getattr(self.capabilities.session_capabilities, "title", None) is not None

    @property
    def can_delete(self) -> bool:
        return getattr(self.capabilities.session_capabilities, "delete", None) is not None

    async def rename_session(self, session_id: str, title: str) -> str:
        """The title as the agent stored it. The session need not be open."""
        if not self.can_rename:
            raise AcpError(f"This version of {self.label} cannot rename a chat. Update it.")
        answer = await self._request(lambda conn: conn.set_session_title(session_id=session_id, title=title))
        return answer.title

    async def delete_session(self, session_id: str) -> None:
        """Delete a session in the agent's own history, for good."""
        if not self.can_delete:
            raise AcpError(f"This version of {self.label} cannot delete a chat. Update it.")
        if self.running_session == session_id:
            raise AcpBusy("This chat is running a turn. Stop it before deleting the chat.")
        await self._request(lambda conn: conn.delete_session(session_id=session_id))
        self._sessions.pop(session_id, None)

    def options(self, session_id: str) -> list[dict]:
        return self._session(session_id).options

    async def set_option(self, session_id: str, option_id: str, value: str | bool) -> list[dict]:
        self._session(session_id)
        answer = await self._request(lambda conn: conn.set_config_option(
            config_id=option_id, session_id=session_id, value=value))
        self._set_options(session_id, answer.config_options)
        return self.options(session_id)

    def _session(self, session_id: str) -> _Session:
        session = self._sessions.get(session_id)
        if session is None:
            raise AcpError(f"The chat {session_id} is not open in {self.label}.")
        return session

    def _set_options(self, session_id: str, options: list | None) -> None:
        session = self._session(session_id)
        session.options = config_options(options)
        self._send(session_id, "config_options", options=session.options)

    # ── a turn ──────────────────────────────────────────────────────────────

    async def prompt(self, session_id: str, content: list) -> str:
        """Run one turn and return ACP's stop reason, or ``"error"``.

        What happens in it, failures included, reaches the window as events
        between ``agent_started`` and ``agent_finished``. Raises only when no
        turn was started.
        """
        session = self._session(session_id)
        if self._turn is not None:
            raise AcpBusy(f"{self.label} is already running a turn.")
        self._check_content(content)
        if self._conn is None:
            raise AcpError(f"{self.label} is not running.")
        session.text, session.message_id, session.interrupted, session.tools = "", None, False, {}
        turn = self._turn = _Turn(session_id)
        self._send(session_id, "agent_started")
        request = asyncio.ensure_future(self._request(
            lambda conn: conn.prompt(session_id=session_id, prompt=content)))
        try:
            try:
                await asyncio.wait({request})
            except asyncio.CancelledError:
                # The caller is gone, the agent is not: stop it before leaving.
                await self.cancel(session_id)
                await asyncio.wait({request})
                self._finish(session, turn, request)
                raise
            return self._finish(session, turn, request)
        finally:
            if turn.watchdog is not None:
                turn.watchdog.cancel()
            self._dismiss_questions(session_id)
            self._turn = None
            self._send(session_id, "agent_finished")

    def _finish(self, session: _Session, turn: _Turn, request: asyncio.Future) -> str:
        error = request.exception()
        if error is not None:
            if turn.cancelled:
                _log.info("%s ended a stopped turn with: %s", self.label, error)
                self._send(turn.session_id, "cancelled")
                return "cancelled"
            if not isinstance(error, AcpError):
                _log.error("The turn failed", exc_info=error)
            if session.text.strip():
                self._send(turn.session_id, "agent_response", response=session.text)
            self._send(turn.session_id, "error", message=str(error))
            return "error"
        reason = request.result().stop_reason
        if reason == "cancelled":
            self._send(turn.session_id, "cancelled")
            return reason
        stopped = None if reason == "end_turn" else _STOP_MESSAGES.get(
            reason, f"The agent stopped before finishing ({reason}).")
        if session.text.strip() or stopped is None:
            self._send(turn.session_id, "agent_response", response=session.text)
        if stopped:
            self._send(turn.session_id, "error", message=stopped)
        return reason

    def _check_content(self, content: list) -> None:
        offered = self.capabilities.prompt_capabilities or schema.PromptCapabilities()
        needs = {"image": offered.image, "audio": offered.audio, "resource": offered.embedded_context}
        for block in content:
            if not needs.get(block.type, True):
                raise AcpError(f"{self.label} does not take {block.type} content in a message.")

    async def cancel(self, session_id: str) -> bool:
        """Stop the session's turn. False when it is running none.

        The agent ends the turn itself; one that does not within
        ``CANCEL_TIMEOUT`` has its process ended.
        """
        turn = self._turn
        if turn is None or turn.session_id != session_id:
            return False
        if not turn.cancelled:
            turn.cancelled = True
            turn.watchdog = asyncio.create_task(self._end_unstoppable())
            self._dismiss_questions(session_id)
            try:
                await self._conn.cancel(session_id=session_id)
            except (ConnectionError, AttributeError):
                pass  # the process is gone, and the turn ends with it
        return True

    async def _end_unstoppable(self) -> None:
        await asyncio.sleep(CANCEL_TIMEOUT)
        _log.error("%s did not stop its turn within %.0f s; ending its process", self.label, CANCEL_TIMEOUT)
        self._signal(self._process, force=True)

    # ── questions ───────────────────────────────────────────────────────────

    def answer(self, request_id: str, value: str) -> bool:
        """Answer an ``input_request`` with one of its options.

        False when the question is no longer open. A reviewed plan is answered
        with JSON (``{"response", "editedContent"}``); ACP has no way to send
        the edited text back, so approving an edited plan raises `AcpError` and
        leaves the question open.
        """
        question = self._questions.get(request_id)
        if question is None or question.future.done():
            return False
        if question.plan is not None:
            try:
                review = json.loads(value)
            except ValueError:
                review = None
            if isinstance(review, dict):
                value = str(review.get("response") or "")
                if value in ("yes", "always") and review.get("editedContent", question.plan) != question.plan:
                    raise AcpError(
                        "An edited plan cannot be sent to the agent. Reject it and write the change you "
                        "want as a message, or approve the plan as it was written."
                    )
        if value != "no" and value not in question.option_ids:
            raise AcpError(f"'{value}' is not an answer to this question.")
        question.future.set_result(question.option_ids.get(value))
        return True

    def _dismiss_questions(self, session_id: str | None = None) -> None:
        for question in self._questions.values():
            if session_id in (None, question.session_id) and not question.future.done():
                question.future.set_result(None)

    async def _ask(self, session_id: str, call: schema.ToolCallUpdate, options: list) -> str | None:
        """Show a permission request; the chosen option's id, or None when dismissed."""
        turn = self._turn
        if turn is None or turn.session_id != session_id or turn.cancelled:
            return None
        option_ids, choices = {}, []
        for option in options:
            # Two options of one kind: the second is told apart by its own id.
            value = _ANSWER_OF_KIND[option.kind]
            value = option.option_id if value in option_ids else value
            option_ids[value] = option.option_id
            choices.append({"value": value, "label": option.name, "kind": option.kind})
        known = self._session(session_id).tools.get(call.tool_call_id, {})
        text, diffs = _tool_content(call.content)
        title = call.title or known.get("title") or call.name or self.label
        event = {
            "id": uuid.uuid4().hex, "type": "confirm", "prompt": title, "default": "no",
            # Refusing is always possible, even when the agent offers no such option.
            "options": list(dict.fromkeys(["no", *option_ids])),
            "choices": choices, "call_id": call.tool_call_id, "diffs": diffs,
            # For the dialog: what kind of action it is, and its edits as a person reads them.
            # The title cannot name the file: agy writes it from the folder of its process.
            "kind": call.kind or known.get("kind") or "other", "note": text,
            "changes": edit_preview(diffs, self._session(session_id).cwd),
            # What is being approved: the title may name only the tool.
            "arguments": known.get("arguments", {}),
            "locations": _locations(call.locations) or known.get("locations", []),
        }
        plan = text if (call.kind or known.get("kind")) == "switch_mode" and text else None
        if plan is not None:
            event["markdown_content"] = plan
        elif text:
            event["prompt"] = f"{title}\n\n{text}"
        question = _Question(session_id, asyncio.get_running_loop().create_future(), option_ids, plan)
        self._questions[event["id"]] = question
        try:
            self._send(session_id, "input_request", **event)
            return await question.future
        finally:
            del self._questions[event["id"]]
            self._send(session_id, "input_request_closed", id=event["id"])

    # ── what the agent reports ──────────────────────────────────────────────

    def _send(self, session_id: str, event: str, **data) -> None:
        try:
            self._emit(session_id, {"event": event, "agent": self.label, **data})
        except Exception:
            _log.exception("The window could not take the event %r", event)

    def _update(self, session_id: str, update: Any) -> None:
        kind = getattr(update, "session_update", "")
        session = self._sessions.get(session_id)
        if session is None:
            _log.warning("%s sent %r for a chat that is not open", self.label, kind)
            return
        if kind in ("agent_message_chunk", "user_message_chunk"):
            self._message(session_id, session, update, "user" if kind[0] == "u" else "assistant")
        elif kind == "agent_thought_chunk":
            if session.replay is None:
                self._send(session_id, "thought", content=_content_text(update.content))
        elif kind in ("tool_call", "tool_call_update"):
            if session.replay is None:
                self._tool(session_id, session, update)
        elif kind == "plan":
            self._send(session_id, "task_list", tasks=[
                {"content": entry.content, "status": entry.status, "priority": entry.priority}
                for entry in update.entries])
        elif kind == "usage_update":
            self._send(session_id, "token_usage", prompt_tokens=update.used, context_window=update.size)
        elif kind == "config_option_update":
            self._set_options(session_id, update.config_options)
        elif kind == "available_commands_update":
            self._send(session_id, "available_commands", commands=_commands(update.available_commands))
        elif kind == "session_info_update":
            if update.title is not None:
                self._send(session_id, "session_title", title=update.title)
        else:
            _log.info("%s sent a session update this window does not show: %r", self.label, kind)

    def _message(self, session_id: str, session: _Session, update: Any, role: str) -> None:
        text = _content_text(update.content)
        # Chunks of one message share its id; a new id is a new paragraph.
        new_message = update.message_id is not None and update.message_id != session.message_id
        session.message_id = update.message_id
        if session.replay is not None:
            last = session.replay[-1] if session.replay else None
            if update.message_id is not None and not new_message and last and last["role"] == role:
                last["content"] += text
            else:
                session.replay.append({"role": role, "content": text})
            return
        if role == "user":
            return  # the window shows what it sent
        if (new_message or session.interrupted) and session.text and not session.text.endswith("\n\n"):
            text = "\n\n" + text.lstrip("\n")
        session.interrupted = False
        session.text += text
        self._send(session_id, "stream_chunk", content=text)

    def _tool(self, session_id: str, session: _Session, update: Any) -> None:
        """Announce a call once, and its result once, whatever order they are reported in."""
        call_id = update.tool_call_id
        known = session.tools.get(call_id)
        call = known or {"title": "", "name": "", "kind": "other", "locations": [],
                         "arguments": {}, "result": "", "diffs": [], "ended": False}
        session.tools[call_id] = call
        call["title"] = update.title or call["title"]
        call["name"] = update.name or call["name"]
        call["kind"] = update.kind or call["kind"]
        if update.locations is not None:
            call["locations"] = _locations(update.locations)
        if isinstance(update.raw_input, dict):
            call["arguments"] = update.raw_input
        if update.content is not None:
            call["result"], call["diffs"] = _tool_content(update.content)
        # The title is what the agent shows the user: "name(arguments)" or a sentence.
        name, title = call["name"], call["title"]
        summary = title
        if name and title.startswith(name):
            summary = title[len(name):]
            if summary.startswith("(") and summary.endswith(")"):
                summary = summary[1:-1]
        shown = {
            "tool": name or title or call["kind"], "summary": summary if name else "", "call_id": call_id,
            "kind": call["kind"], "locations": call["locations"],
        }
        if known is None:
            session.interrupted = True
            self._send(session_id, "tool_call", arguments=call["arguments"], **shown)
        if update.status in ("completed", "failed") and not call["ended"]:
            call["ended"] = True
            self._send(session_id, "tool_result", result=call["result"], diffs=call["diffs"],
                       is_error=update.status == "failed", **shown)


class _Client:
    """The methods an agent can call, for the SDK's dispatcher."""

    def __init__(self, agent: AcpAgent) -> None:
        self._agent = agent

    def on_connect(self, conn) -> None:
        pass

    async def session_update(self, session_id: str, update: Any, **_kwargs) -> None:
        self._agent._update(session_id, update)

    async def request_permission(self, session_id: str, tool_call, options: list, **_kwargs):
        chosen = await self._agent._ask(session_id, tool_call, options)
        outcome = (schema.DeniedOutcome(outcome="cancelled") if chosen is None
                   else schema.AllowedOutcome(outcome="selected", option_id=chosen))
        return schema.RequestPermissionResponse(outcome=outcome)
