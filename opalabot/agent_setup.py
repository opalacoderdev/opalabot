"""Getting the external agents of the chat ready (docs/specs/external_chats.md).

`AgentSetup` answers Settings > External agents in the chat: whether Claude Code and Antigravity CLI
can answer in the chat, what is missing, and its installation.

* **What the user has is used.** Only what is missing is downloaded, from its publisher
  and with its checksum checked: the adapter and Node.js into ``<opalabot home>/agent``,
  Antigravity CLI into ``<opalabot home>/bin``, and Claude Code where Anthropic's own
  installer puts it.
* **One job at a time** runs in a thread and keeps its events, so the settings can be
  closed and opened again while it works.
* **Nothing is decided here**: an installation starts only when the request says so.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request
import zipfile
from collections import deque
from collections.abc import Callable

from . import antigravity_agent, claude_agent
from .agent_clis import chat_agent_search_path
from .external_tools import install_executable_from_archive, user_tools_bin_dir
from .subprocess_utils import UTF8_TEXT_KWARGS

_log = logging.getLogger(__name__)

_MAX_EVENTS = 400


class SetupError(RuntimeError):
    """The setup cannot go on. ``code`` is for the settings, the message for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def agent_dir() -> str:
    from .config import get_opalabot_home

    return os.path.join(get_opalabot_home(), "agent")


class _Job:
    """Work in a thread, with numbered events for a dialog that comes and goes."""

    def __init__(self, kind: str, work: Callable[["_Job"], None], **details) -> None:
        self.kind, self.details = kind, details
        self.state = "running"
        self.error: dict | None = None
        self._events: deque[dict] = deque(maxlen=_MAX_EVENTS)
        self._count = 0
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._cancelled = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(work,), name=f"agent-setup-{kind}", daemon=True)
        self._thread.start()

    def _run(self, work) -> None:
        state, error = "done", None
        try:
            work(self)
            self.check()
        except SetupError as exc:
            state, error = "error", {"code": exc.code, "message": str(exc)}
        except Exception as exc:
            _log.exception("The agent setup failed")
            state, error = "error", {"code": "failed", "message": str(exc) or type(exc).__name__}
        if self._cancelled.is_set():
            state, error = "cancelled", None
        self.error, self.state = error, state

    def emit(self, event: str, **data) -> None:
        with self._lock:
            self._count += 1
            self._events.append({"n": self._count, "event": event, **data})

    def check(self) -> None:
        if self._cancelled.is_set():
            raise SetupError("cancelled", "Cancelled.")

    def start(self, argv: list[str], env: dict[str, str], *, merge: bool) -> subprocess.Popen:
        """Start *argv*, which `cancel` ends. *merge* puts its stderr in its output."""
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        with self._lock:
            self.check()
            self._process = subprocess.Popen(
                argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT if merge else subprocess.PIPE, **flags, **UTF8_TEXT_KWARGS)
        return self._process

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            process = self._process
        if process is not None and process.poll() is None:
            process.terminate()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def snapshot(self, since: int = 0) -> dict:
        with self._lock:
            events = [event for event in self._events if event["n"] > since]
        return {"kind": self.kind, "state": self.state, "error": self.error, "events": events, **self.details}


def _download(job: _Job, url: str, target: str, seen, digest: str) -> None:
    """*url* into *target*, refused unless the hash *seen* ends as *digest*."""
    done = percent = 0
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(target, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            while chunk := response.read(1 << 18):
                job.check()
                out.write(chunk)
                seen.update(chunk)
                done += len(chunk)
                if not total or (now := int(100 * done / total)) != percent:
                    percent = now if total else None
                    job.emit("progress", completed=done, total=total or None, percent=percent)
    except OSError as exc:
        raise SetupError("download_failed", f"{url} could not be downloaded: {exc}") from exc
    if seen.hexdigest() != digest:
        raise SetupError("bad_checksum", f"{os.path.basename(target)} does not have the expected checksum; "
                                         "it was not installed.")


_MODULES = {"claude": claude_agent, "antigravity": antigravity_agent}


class AgentSetup:
    """What the settings ask and start. *environment* is the one external programs get."""

    def __init__(self, environment: Callable[[], dict[str, str]]) -> None:
        self._environment = environment
        self._job: _Job | None = None
        self._starting = threading.Lock()

    # ── what there is ───────────────────────────────────────────────────────

    def _env(self) -> dict[str, str]:
        return {**self._environment(), "PATH": chat_agent_search_path()}

    def state(self) -> dict:
        env = self._env()
        return {
            "agents": {name: module.state(env, env["PATH"]) for name, module in _MODULES.items()},
            "folders": {"agent": agent_dir(), "programs": user_tools_bin_dir()},
            "job": self.job(),
        }

    def signed_in(self, agent: str) -> bool:
        """Whether *agent*, ``claude`` or ``antigravity``, can answer in the chat now."""
        module = _MODULES.get(agent)
        if module is None:
            raise SetupError("unknown_agent", f"There is no sign-in for '{agent}'.")
        env = self._env()
        return module.state(env, env["PATH"])["status"] == "ok"

    # ── jobs ────────────────────────────────────────────────────────────────

    def job(self, since: int = 0) -> dict | None:
        return self._job.snapshot(since) if self._job is not None else None

    @property
    def busy(self) -> bool:
        return self._job is not None and self._job.state == "running"

    def _start(self, kind: str, work, **details) -> dict:
        with self._starting:
            if self.busy:
                raise SetupError("busy", "Another step of the setup is still running.")
            self._job = _Job(kind, work, **details)
        return self._job.snapshot()

    def cancel(self) -> None:
        if self._job is not None:
            self._job.cancel()

    def install_claude(self) -> dict:
        """What is missing of Claude Code, Node.js and the adapter. What the user has is used."""
        env = self._env()
        found = claude_agent.state(env, env["PATH"])
        if found["status"] == "outdated":
            raise SetupError("outdated", f"{claude_agent.CLAUDE.label} is too old. Update it and try again.")
        if "node" in found["downloads"]:
            try:
                claude_agent.node_download()  # refused before a job when the machine has none
            except ValueError as exc:
                raise SetupError("unsupported_machine", str(exc)) from exc
        return self._start("install_claude", lambda job: self._install_claude(job, env, found["downloads"]))

    def _install_claude(self, job: _Job, env: dict[str, str], missing: list[str]) -> None:
        if "node" in missing:
            self._install_node(job)
        if "adapter" in missing:
            self._install_adapter(job, env)
        if "claude" in missing:
            self._install_claude_code(job, env)

    @staticmethod
    def _run_logged(job: _Job, argv: list[str], env: dict[str, str]) -> tuple[int, str]:
        """The exit code of *argv* and the end of what it printed, which the settings also show."""
        process = job.start(argv, env, merge=True)
        tail: deque[str] = deque(maxlen=12)
        for line in process.stdout:
            if line.strip():
                tail.append(line.rstrip())
                job.emit("log", message=line.rstrip()[:300])
        code = process.wait()
        job.check()
        return code, "\n".join(tail)

    def _install_claude_code(self, job: _Job, env: dict[str, str]) -> None:
        # What Anthropic's installer script does, without needing curl or a shell.
        job.emit("step", step="download_claude")
        try:
            url, digest = claude_agent.release()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise SetupError("download_failed", str(exc)) from exc
        root = agent_dir()
        os.makedirs(root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="claude-", dir=root) as scratch:
            file = os.path.join(scratch, os.path.basename(url))
            _download(job, url, file, hashlib.sha256(), digest)
            os.chmod(file, 0o755)
            job.emit("step", step="install_claude")
            code, tail = self._run_logged(job, claude_agent.install_program_argv(file), env)
        if code != 0 or not os.path.exists(claude_agent.claude_launcher()):
            raise SetupError("install_failed", f"The installation ended with exit code {code}.\n{tail}")

    @staticmethod
    def _install_node(job: _Job) -> None:
        """Node.js for the adapter alone: the terminals do not get it."""
        url, digest = claude_agent.node_download()
        root = claude_agent.nodes_dir()
        os.makedirs(root, exist_ok=True)
        job.emit("step", step="download_node")
        with tempfile.TemporaryDirectory(prefix="new-", dir=root) as scratch:
            archive = os.path.join(scratch, os.path.basename(url))
            _download(job, url, archive, hashlib.sha256(), digest)
            job.emit("step", step="install_node")
            unpacked = os.path.join(scratch, "unpacked")
            if archive.endswith(".zip"):
                with zipfile.ZipFile(archive) as source:
                    source.extractall(unpacked)
            else:
                with tarfile.open(archive) as source:
                    source.extractall(unpacked, filter="data")
            (folder,) = os.listdir(unpacked)  # the archive holds one folder, named after the version
            folder = os.path.join(unpacked, folder)
            if not all(map(os.path.isfile, claude_agent.node_files(folder))):
                raise SetupError("install_failed", "The archive of Node.js is not as expected.")
            job.check()
            shutil.rmtree(claude_agent.node_dir(), ignore_errors=True)
            os.replace(folder, claude_agent.node_dir())
            for name in os.listdir(root):  # what an earlier version of this window installed
                if name not in (claude_agent.NODE_VERSION, os.path.basename(scratch)):
                    shutil.rmtree(os.path.join(root, name), ignore_errors=True)

    def _install_adapter(self, job: _Job, env: dict[str, str]) -> None:
        root = claude_agent.adapters_dir()
        os.makedirs(root, exist_ok=True)
        found = claude_agent.find_node(env["PATH"], env)
        if not found:
            raise SetupError("install_failed", "Node.js was installed, but it does not run.")
        node, npm = found
        env = {**env, "PATH": os.pathsep.join((os.path.dirname(node), env["PATH"]))}
        folder = tempfile.mkdtemp(prefix="new-", dir=root)  # takes its place only when complete
        try:
            job.emit("step", step="install_adapter")
            code, tail = self._run_logged(job, claude_agent.install_argv(npm, folder), env)
            if code != 0 or not os.path.isfile(claude_agent.adapter_script(folder)):
                raise SetupError("install_failed", f"The installation ended with exit code {code}.\n{tail}")
            for name in os.listdir(root):  # what an earlier version of this window installed
                if os.path.join(root, name) != folder:
                    shutil.rmtree(os.path.join(root, name), ignore_errors=True)
            os.replace(folder, claude_agent.adapter_dir())
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def install_antigravity(self) -> dict:
        """Google's program, in this application's folder. One the user has is left alone."""
        env = self._env()
        if antigravity_agent.state(env, env["PATH"])["status"] != "missing":
            raise SetupError("installed", f"{antigravity_agent.ANTIGRAVITY.label} is already installed.")
        return self._start("install_antigravity", self._install_antigravity)

    @staticmethod
    def _install_antigravity(job: _Job) -> None:
        # Not with Google's installer script: it also changes the user's shell configuration.
        job.emit("step", step="download_antigravity")
        try:
            url, digest = antigravity_agent.release()
        except (OSError, ValueError) as exc:
            raise SetupError("download_failed", str(exc)) from exc
        root, name = user_tools_bin_dir(), antigravity_agent.EXECUTABLE
        os.makedirs(root, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".new-", dir=root) as scratch:
            file = os.path.join(scratch, os.path.basename(url))
            _download(job, url, file, hashlib.sha512(), digest)
            job.emit("step", step="install_antigravity")
            if file.endswith(".tar.gz"):
                install_executable_from_archive(file, name, scratch, member=antigravity_agent.ARCHIVE_MEMBER)
            elif file.endswith(".exe"):
                os.replace(file, os.path.join(scratch, name))
            else:
                raise SetupError("install_failed", f"{os.path.basename(url)} is not a file this window can install.")
            job.check()
            os.replace(os.path.join(scratch, name), os.path.join(root, name))
