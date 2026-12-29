"""Claude Code as an agent of the chat (docs/specs/external_chats.md).

Claude Code does not speak the Agent Client Protocol itself. The adapter of the
protocol's own organization, ``claude-agent-acp``, does it for it: a Node.js program,
installed in this application's folder when the user asks, that runs Claude Code
**unmodified**: the one the user has or, without one, the one Anthropic publishes, put
where Anthropic's own installer puts it (`release`, `install_program_argv`). Node.js is
the user's when it is new enough, and otherwise a copy only this window uses.

**Signing in is Claude Code's.** The chat uses whatever sign-in the user has in Claude
Code, an API key in the user's environment included: this window removes no way of
signing in, and never reads, stores or passes on a credential. `state` names the key
Claude Code says it uses, because its use is billed. Whoever is not signed in is sent
to Claude Code's own ``claude auth login``, in a terminal. Keys OpalaBot loaded for its
own models are not in the environment given here (`ide_server._external_agent_env`).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request

from .agent_clis import AGENT_CLIS, AgentCliError, claude_launcher, find_cli, not_found_message
from .config import get_opalabot_home
from .external_tools import executable_name
from .subprocess_utils import UTF8_TEXT_KWARGS

CLAUDE = AGENT_CLIS["claude"]

#: The adapter this window was tested with, and what that version asks for.
ADAPTER = "@agentclientprotocol/claude-agent-acp"
ADAPTER_VERSION = "0.120.1"
MIN_CLAUDE = (2, 1, 327)
MIN_NODE = (22,)

#: Where Anthropic's own installer (https://claude.ai/install.sh) reads the current
#: version and its SHA-256, and gets the program.
RELEASES = "https://downloads.claude.ai/claude-code-releases"

#: The Node.js for a computer without one, as https://nodejs.org/dist publishes it.
NODE_VERSION = "26.15.1"
_NODE_FILES = {
    ("linux", "x64"): ("linux-x64.tar.gz", "1866b4e5a0116e006cdffd40c32980429760613406df18fa5e8900efd0a662cd"),
    ("linux", "arm64"): ("linux-arm64.tar.gz", "445cbe20f8dd106dabd470c81bcb0f7758684dac81dc2b68dffcb8af6de927b5"),
    ("darwin", "x64"): ("darwin-x64.tar.gz", "e03baed9ebdf74d98987bff133984d3546458ace517fe6669c6e995ff0c61a32"),
    ("darwin", "arm64"): ("darwin-arm64.tar.gz", "61736b6519adcc3142aba5a7cffe0763cd750f96b58a27ea4c95f109d9fe6515"),
    ("win32", "x64"): ("win-x64.zip", "d2547f11d5f9b9d227c73ae32ce7c47ea9acfdf1fe77421268909c5e0c37de1e"),
    ("win32", "arm64"): ("win-arm64.zip", "41319cc1ed09ff2ec785fcc23343867d03e9479c5ebed3546a7fa50fb220729a"),
}

_ASK_TIMEOUT = 30.0

def adapters_dir() -> str:
    return os.path.join(get_opalabot_home(), "agent", "claude")


def adapter_dir() -> str:
    return os.path.join(adapters_dir(), ADAPTER_VERSION)


def adapter_script(folder: str | None = None) -> str:
    return os.path.join(folder or adapter_dir(), "node_modules", *ADAPTER.split("/"), "dist", "index.js")


def installed() -> bool:
    return os.path.isfile(adapter_script())


def _machine() -> tuple[str, str]:
    machine = platform.machine().lower()
    system = "linux" if sys.platform.startswith("linux") else sys.platform
    return system, {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}.get(machine, machine)


def release() -> tuple[str, str]:
    """``(address, sha256)`` of the current Claude Code for this machine; `OSError` or `ValueError`."""
    system, machine = _machine()
    name = f"{system}-{machine}"
    if system == "linux" and platform.libc_ver()[0] != "glibc":
        name += "-musl"
    with urllib.request.urlopen(f"{RELEASES}/latest", timeout=60) as response:
        version = response.read(100).decode("ascii", "replace").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[\w.]+)?", version):
        raise ValueError(f"The answer of Anthropic's server about {CLAUDE.label} was not understood.")
    with urllib.request.urlopen(f"{RELEASES}/{version}/manifest.json", timeout=60) as response:
        found = json.load(response)["platforms"].get(name)
    if not found:
        raise ValueError(f"{CLAUDE.label} has no version for this machine ({name}).")
    if not re.fullmatch(r"[0-9a-f]{64}", found["checksum"]):
        raise ValueError(f"The answer of Anthropic's server about {CLAUDE.label} was not understood.")
    return f"{RELEASES}/{version}/{name}/{executable_name('claude')}", found["checksum"]


def install_program_argv(downloaded: str) -> list[str]:
    """The program's own command to install itself, the last step of Anthropic's installer.

    It writes only ``~/.local`` and ``~/.claude``, and from there it updates itself.
    """
    return [downloaded, "install"]


def nodes_dir() -> str:
    return os.path.join(get_opalabot_home(), "agent", "node")


def node_dir() -> str:
    return os.path.join(nodes_dir(), NODE_VERSION)


def node_download() -> tuple[str, str]:
    """``(address, sha256)`` of Node.js for this machine, or `ValueError`."""
    system, machine = _machine()
    if (system, machine) not in _NODE_FILES or (system == "linux" and platform.libc_ver()[0] != "glibc"):
        raise ValueError(f"Node.js cannot be installed from here on this machine ({system} {machine}). Install "
                         f"Node.js {_dotted(MIN_NODE)} or newer, with npm, and try again.")
    name, digest = _NODE_FILES[(system, machine)]
    return f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-{name}", digest


def node_files(folder: str) -> tuple[str, str]:
    """The program and npm's script inside a folder unpacked from Node.js's own archive."""
    if sys.platform == "win32":
        return os.path.join(folder, "node.exe"), os.path.join(folder, "node_modules", "npm", "bin", "npm-cli.js")
    return (os.path.join(folder, "bin", "node"),
            os.path.join(folder, "lib", "node_modules", "npm", "bin", "npm-cli.js"))


def find_node(search_path: str, env: dict[str, str] | None = None) -> tuple[str, list[str]] | None:
    """``(node, what runs npm)``: the user's when it is new enough, else this window's copy."""
    node, npm = (shutil.which(name, path=search_path) for name in ("node", "npm"))
    if node and npm and _version(_run([node, "--version"], {**(env or os.environ), "PATH": search_path})) >= MIN_NODE:
        return node, [npm]
    node, script = node_files(node_dir())
    return (node, [node, script]) if os.path.isfile(node) and os.path.isfile(script) else None


def install_argv(npm: list[str], folder: str) -> list[str]:
    """Without the copy of Claude Code the adapter would bring, and running no package's script."""
    return [*npm, "install", "--prefix", folder, "--omit=optional", "--ignore-scripts", "--no-audit", "--no-fund",
            f"{ADAPTER}@{ADAPTER_VERSION}"]


def command(search_path: str) -> tuple[list[str], dict[str, str]]:
    """What starts the adapter and the variables it needs, or `AgentCliError`."""
    claude = find_cli(CLAUDE, search_path)
    if not claude:
        raise AgentCliError("not_found", not_found_message(CLAUDE))
    node = find_node(search_path)
    if not node or not installed():
        raise AgentCliError("not_installed", "What connects Claude Code to the chat is not installed. "
                                             "Open Settings > External agents in the chat.")
    return [node[0], adapter_script()], {"CLAUDE_CODE_EXECUTABLE": claude}


def _run(argv: list[str], env: dict[str, str]) -> str:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        return subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=_ASK_TIMEOUT,
                              **flags, **UTF8_TEXT_KWARGS).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _version(text: str) -> tuple[int, ...]:
    found = re.search(r"\d+(?:\.\d+)*", text)
    return tuple(int(part) for part in found.group().split(".")) if found else ()


def _dotted(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def state(env: dict[str, str], search_path: str) -> dict:
    """What the settings show. ``status`` is the first thing that is missing.

    ``missing``, ``outdated``, ``not_installed``, ``signed_out`` or ``ok``. ``downloads``
    is what installing would bring: ``claude``, ``node``, ``adapter``. ``api_key`` is the
    name of the key Claude Code uses in place of a plan, never its value.
    """
    env = {**env, "PATH": search_path}
    found = {"status": "missing", "version": "", "plan": "", "api_key": "", "needs": "", "adapter": f"{ADAPTER}@{ADAPTER_VERSION}",
             "launcher": claude_launcher(), "downloads": []}
    claude = find_cli(CLAUDE, search_path)
    found["downloads"] = [name for name, there in (("claude", claude), ("node", find_node(search_path, env)),
                                                   ("adapter", installed())) if not there]
    if not claude:
        return found
    version = _version(_run([claude, "--version"], env))
    found["version"] = _dotted(version)
    if version < MIN_CLAUDE:
        return {**found, "status": "outdated", "needs": _dotted(MIN_CLAUDE)}
    if found["downloads"]:
        return {**found, "status": "not_installed"}
    try:
        account = json.loads(_run([claude, "auth", "status", "--json"], env))
    except ValueError:
        account = {}
    if not isinstance(account, dict) or not account.get("loggedIn"):
        return {**found, "status": "signed_out"}
    return {**found, "status": "ok", "plan": str(account.get("subscriptionType") or ""),
            "api_key": str(account.get("apiKeySource") or "")}
