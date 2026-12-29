"""Antigravity CLI as an agent of the chat (docs/specs/external_chats.md).

``agy`` speaks the Agent Client Protocol itself (``agy acp``), so nothing stands between
it and the window: this module finds it, says what is missing and knows where Google
publishes it.

**The program is Google's, unmodified, and so is the sign-in.** Clause 6 of Antigravity's
terms allows a third-party interface over ACP and forbids using its credentials anywhere
else (https://antigravity.google/terms, read on 2026-12-27). This window never reads,
stores or passes on a credential: it asks only ``agy login --status``, and whoever is not
signed in is sent to ``agy login`` in a terminal. A key in the user's own environment is
left where it is; those OpalaBot loaded for its own models are not handed over.
"""

from __future__ import annotations

import json
import platform
import re
import subprocess
import sys
import urllib.request

from .agent_clis import AGENT_CLIS, AgentCliError, find_cli, not_found_message
from .external_tools import executable_name
from .subprocess_utils import UTF8_TEXT_KWARGS

ANTIGRAVITY = AGENT_CLIS["antigravity"]
EXECUTABLE = executable_name(ANTIGRAVITY.executable)

#: The version this window was tested with. The program updates itself.
MIN_VERSION = (1, 6, 4)

#: Where Google's own installer (https://antigravity.google/cli/install.sh) reads the
#: address and the SHA-512 of the current version of each system.
RELEASES = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests"
#: The only place the program is accepted from.
DOWNLOADS = "https://storage.googleapis.com/antigravity-public/"
#: The program's name inside the archive of Linux and macOS; Windows gets it bare.
ARCHIVE_MEMBER = "antigravity"

_ASK_TIMEOUT = 30.0

def command(search_path: str) -> tuple[list[str], dict[str, str]]:
    executable = find_cli(ANTIGRAVITY, search_path)
    if not executable:
        raise AgentCliError("not_found", not_found_message(ANTIGRAVITY))
    return [executable, "acp"], {}


def release() -> tuple[str, str]:
    """``(address, sha512)`` of the current version for this machine; `OSError` or `ValueError`."""
    machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    system = {"win32": "windows"}.get(sys.platform, "linux" if sys.platform.startswith("linux") else sys.platform)
    if system not in ("linux", "darwin", "windows") or machine not in ("amd64", "arm64"):
        raise ValueError(f"{ANTIGRAVITY.label} has no version for this machine ({system} {machine}).")
    with urllib.request.urlopen(f"{RELEASES}/{system}_{machine}.json", timeout=60) as response:
        found = json.load(response)
    url, digest = str(found.get("url") or ""), str(found.get("sha512") or "").lower()
    if not url.startswith(DOWNLOADS) or not re.fullmatch(r"[0-9a-f]{128}", digest):
        raise ValueError(f"The answer of Google's server about {ANTIGRAVITY.label} was not understood.")
    return url, digest


def _run(argv: list[str], env: dict[str, str]) -> tuple[int, str]:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=_ASK_TIMEOUT,
                              **flags, **UTF8_TEXT_KWARGS)
        return done.returncode, done.stdout
    except (OSError, subprocess.SubprocessError):
        return -1, ""


def state(env: dict[str, str], search_path: str) -> dict:
    """What the settings show: ``missing``, ``broken``, ``outdated``, ``signed_out`` or ``ok``."""
    env = {**env, "PATH": search_path}
    found = {"status": "missing", "version": "", "needs": ""}
    executable = find_cli(ANTIGRAVITY, search_path)
    if not executable:
        return found
    version = re.search(r"\d+(?:\.\d+)+", _run([executable, "--version"], env)[1])
    if not version:
        return {**found, "status": "broken"}
    found["version"] = version.group()
    if tuple(int(part) for part in version.group().split(".")) < MIN_VERSION:
        return {**found, "status": "outdated", "needs": ".".join(map(str, MIN_VERSION))}
    signed_in = _run([executable, "login", "--status"], env)[0] == 0
    return {**found, "status": "ok" if signed_in else "signed_out"}
