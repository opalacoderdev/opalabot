"""Setting up the external agents of the chat (opalabot/agent_setup.py and the agents), with stand-ins.

No real agent runs here, and nobody's sign-in is read.
"""

import asyncio
import hashlib
import io
import json
import os
import sys
import tarfile
import threading

import pytest

from opalabot import agent_clis, agent_setup, antigravity_agent, claude_agent, external_chats
from opalabot.external_tools import environment_with_managed_tools


def finished(setup):
    setup._job.join(20)
    return setup.job()


def test_one_job_at_a_time_and_cancelling_ends_it():
    setup = agent_setup.AgentSetup(dict)

    def work(job):
        job.emit("step", step="starting")
        while True:
            job.check()
            threading.Event().wait(0.01)

    assert setup.job() is None
    setup._start("install_claude", work)
    with pytest.raises(agent_setup.SetupError) as refused:
        setup._start("install_antigravity", work)
    assert refused.value.code == "busy"
    while not setup.job()["events"]:
        threading.Event().wait(0.01)
    assert setup.job(since=1)["events"] == []
    setup.cancel()
    assert finished(setup)["state"] == "cancelled"


def test_a_download_with_another_checksum_is_refused(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"program")
    setup = agent_setup.AgentSetup(dict)
    target = tmp_path / "target"
    for digest, state in ((hashlib.sha256(b"program").hexdigest(), "done"), ("0" * 64, "error")):
        setup._start("x", lambda job: agent_setup._download(job, source.as_uri(), str(target), hashlib.sha256(), digest))
        assert finished(setup)["state"] == state
    assert setup.job()["error"]["code"] == "bad_checksum"


@pytest.mark.parametrize("account, expected", [
    ({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro", "email": "someone@example.com"},
     {"status": "ok", "plan": "pro", "api_key": ""}),
    ({"loggedIn": True, "authMethod": "api_key", "apiKeySource": "ANTHROPIC_API_KEY"},
     {"status": "ok", "plan": "", "api_key": "ANTHROPIC_API_KEY"}),
    ({"loggedIn": False}, {"status": "signed_out", "plan": "", "api_key": ""}),
    ("not json", {"status": "signed_out", "plan": "", "api_key": ""}),
])
def test_the_state_says_what_the_messages_are_billed_to(monkeypatch, account, expected):
    asked = []

    def run(argv, env):
        asked.append(env)
        return "2.1.358 (Claude Code)" if "--version" in argv else json.dumps(account) if account != "not json" else "?"

    monkeypatch.setattr(claude_agent, "find_cli", lambda *_: "claude")
    monkeypatch.setattr(claude_agent, "find_node", lambda *_: ("node", ["npm"]))
    monkeypatch.setattr(claude_agent, "installed", lambda: True)
    monkeypatch.setattr(claude_agent, "_run", run)
    state = claude_agent.state({"ANTHROPIC_API_KEY": "the user's"}, "p")
    assert {key: state[key] for key in expected} == expected
    assert "someone@" not in json.dumps(state)
    # No way of signing in is taken from the user's own environment.
    assert all(env["ANTHROPIC_API_KEY"] == "the user's" for env in asked)


# ─── Setting Claude Code up ──────────────────────────────────────────────────

SCRIPTS = {
    "claude": '''if [ "$1" = --version ]; then echo "$V (Claude Code)"; exit; fi
echo "{\\"loggedIn\\": $SIGNED, \\"subscriptionType\\": \\"pro\\", \\"email\\": \\"someone@example.com\\"}"''',
    "node": 'echo "v$NODE_V"',
    "npm": '''for a in "$@"; do [ "$p" = --prefix ] && d="$a"; p="$a"; done
echo "$@" > "$OUT/npm-args"; [ -n "$FAIL" ] && echo "no network" && exit 1
mkdir -p "$d/node_modules/@agentclientprotocol/claude-agent-acp/dist"
echo > "$d/node_modules/@agentclientprotocol/claude-agent-acp/dist/index.js"; echo "added 107 packages"''',
}


@pytest.fixture
def machine(tmp_path, monkeypatch):
    if sys.platform == "win32":
        pytest.skip("the stand-in programs are POSIX scripts")
    tools = tmp_path / "tools"
    tools.mkdir()
    for name, body in SCRIPTS.items():
        (tools / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (tools / name).chmod(0o755)
    monkeypatch.setenv("OPALABOT_HOME", str(tmp_path / "gui"))
    monkeypatch.setattr(agent_setup, "chat_agent_search_path", lambda: f"{tools}:/usr/bin:/bin")
    env = {"V": "2.1.358", "NODE_V": "22.4.0", "SIGNED": "true", "OUT": str(tmp_path)}
    return agent_setup.AgentSetup(lambda: {**os.environ, **env}), env, tools


def test_the_setup_names_the_first_thing_missing(machine):
    setup, env, tools = machine
    env["V"] = "2.1.9"
    assert setup.state()["agents"]["claude"]["status"] == "outdated"
    with pytest.raises(agent_setup.SetupError):
        setup.install_claude()
    env.update(V="2.1.358", NODE_V="20.1.0")
    assert setup.state()["agents"]["claude"]["downloads"] == ["node", "adapter"]  # the one there is too old
    env.update(NODE_V="22.4.0")
    assert setup.state()["agents"]["claude"]["status"] == "not_installed"
    assert setup.state()["agents"]["claude"]["downloads"] == ["adapter"]
    setup.install_claude()
    setup._job.join(20)
    assert setup.job()["state"] == "done", setup.job()["error"]
    assert "--ignore-scripts" in (tools.parent / "npm-args").read_text()
    env["SIGNED"] = "false"
    assert setup.state()["agents"]["claude"]["status"] == "signed_out"
    env["SIGNED"] = "true"
    state = setup.state()
    # The account stays out of the answer.
    assert state["agents"]["claude"]["status"] == "ok" and "someone@" not in json.dumps(state)
    (tools / "claude").unlink()
    if not claude_agent.find_cli(claude_agent.CLAUDE, f"{tools}:/usr/bin:/bin"):
        assert setup.state()["agents"]["claude"]["status"] == "missing"


def test_a_failed_installation_leaves_nothing_behind(machine):
    setup, env, _ = machine
    env["FAIL"] = "1"
    setup.install_claude()
    setup._job.join(20)
    assert setup.job()["error"]["code"] == "install_failed" and "no network" in setup.job()["error"]["message"]
    assert not claude_agent.installed() and os.listdir(claude_agent.adapters_dir()) == []


def test_claude_code_and_node_are_installed_when_the_computer_has_neither(machine, monkeypatch, tmp_path):
    """The real job, with stand-ins for what Anthropic and nodejs.org publish."""
    setup, env, tools = machine
    home, site = tmp_path / "home", tmp_path / "site"
    home.mkdir(), site.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in ("claude", "node", "npm"):
        (tools / name).rename(site / name)
    search = f"{tools}:/bin-that-is-not"
    monkeypatch.setattr(agent_setup, "chat_agent_search_path", agent_clis.chat_agent_search_path)
    monkeypatch.setattr(agent_clis, "terminal_search_path", lambda: environment_with_managed_tools({"PATH": search})["PATH"])
    assert setup.state()["agents"]["claude"]["downloads"] == ["claude", "node", "adapter"]

    # Claude Code installs itself: `<downloaded> install`.
    program = (site / "claude").read_text().replace("#!/bin/sh\n", """#!/bin/sh
if [ "$1" = install ]; then /bin/mkdir -p "$HOME/.local/bin"; /bin/cp "$0" "$HOME/.local/bin/claude"; exit; fi
""")
    (site / "claude").write_text(program)
    npm = "lib/node_modules/npm/bin/npm-cli.js"
    top = site / "node-v1"
    (top / "bin").mkdir(parents=True), (top / npm).parent.mkdir(parents=True)
    # The stand-in for node runs npm's script, as node does.
    (top / "bin/node").write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo v26.0.0 && exit\nexec /bin/sh \"$@\"\n")
    (top / "bin/node").chmod(0o755)
    (top / npm).write_text((site / "npm").read_text().replace("mkdir", "/bin/mkdir"))
    with tarfile.open(site / "node.tar.gz", "w:gz") as archive:
        archive.add(top, "node-v1")
    digest = lambda file: hashlib.sha256(file.read_bytes()).hexdigest()
    monkeypatch.setattr(claude_agent, "release", lambda: ((site / "claude").as_uri(), digest(site / "claude")))
    monkeypatch.setattr(claude_agent, "node_download", lambda: ((site / "node.tar.gz").as_uri(), "0" * 64))
    setup.install_claude()
    setup._job.join(20)
    assert setup.job()["error"]["code"] == "bad_checksum" and os.listdir(claude_agent.nodes_dir()) == []

    monkeypatch.setattr(claude_agent, "node_download", lambda: ((site / "node.tar.gz").as_uri(), digest(site / "node.tar.gz")))
    env["SIGNED"] = "false"
    setup.install_claude()
    setup._job.join(20)
    assert setup.job()["state"] == "done", setup.job()["error"]
    found = setup.state()["agents"]["claude"]
    assert found["status"] == "signed_out" and found["downloads"] == []
    argv, needed = claude_agent.command(agent_setup.chat_agent_search_path())
    assert argv[0] == claude_agent.node_files(claude_agent.node_dir())[0]
    assert needed == {"CLAUDE_CODE_EXECUTABLE": str(home / ".local/bin/claude")}
    assert sorted(os.listdir(agent_setup.agent_dir())) == ["claude", "node"]  # no download left behind


def test_signing_in_is_left_to_claude_code_in_a_terminal(machine, monkeypatch, tmp_path):
    from opalabot.ide_server import AsyncHTTPServer

    setup, _, tools = machine
    monkeypatch.setattr(agent_clis, "terminal_search_path", lambda: f"{tools}:/usr/bin:/bin")

    monkeypatch.setattr(external_chats, "is_enabled", lambda: True)
    server = AsyncHTTPServer()

    async def scenario():
        try:
            return await server._external_chats_setup("sign-in", "POST", {}, {"agent": "claude"})  # with no project open
        finally:
            for terminal in server.temp_terminals.values():
                terminal.close()

    status, answer = asyncio.run(scenario())
    assert status == 200 and answer["label"] == "Claude Code"
    assert answer["command_line"].endswith("claude auth login")
    assert answer["term_id"] == "login-claude" and os.path.isdir(answer["folder"])


# ─── Antigravity CLI ─────────────────────────────────────────────────────────

AGY = """#!/bin/sh
case "$1" in --version) echo "$AGY_V";; login) [ "$SIGNED" = true ];; esac
"""


@pytest.fixture
def google(machine, tmp_path, monkeypatch):
    """Google's server with one archive, for a machine without the program."""
    setup, env, tools = machine
    path = f"{tmp_path / 'gui' / 'bin'}:{tools}:/usr/bin:/bin"
    monkeypatch.setattr(agent_setup, "chat_agent_search_path", lambda: path)
    if antigravity_agent.find_cli(antigravity_agent.ANTIGRAVITY, "/usr/bin:/bin"):
        pytest.skip("Antigravity CLI is installed for the whole machine")
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        member = tarfile.TarInfo("antigravity")
        member.size = len(AGY)
        archive.addfile(member, io.BytesIO(AGY.encode()))
    (tmp_path / "agy.tar.gz").write_bytes(data.getvalue())
    published = {"url": (tmp_path / "agy.tar.gz").as_uri(), "sha512": hashlib.sha512(data.getvalue()).hexdigest()}
    monkeypatch.setattr(antigravity_agent, "DOWNLOADS", tmp_path.as_uri())
    monkeypatch.setattr(antigravity_agent, "RELEASES", (tmp_path / "manifests").as_uri())
    monkeypatch.setattr(antigravity_agent.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(antigravity_agent.sys, "platform", "linux")
    (tmp_path / "manifests").mkdir()
    env.update(AGY_V="1.6.4", SIGNED="false")

    def install(**changes):
        (tmp_path / "manifests" / "linux_amd64.json").write_text(json.dumps({**published, **changes}))
        setup.install_antigravity()
        setup._job.join(20)
        return setup.job()

    return setup, env, install, tmp_path / "gui" / "bin"


def test_antigravity_is_installed_and_then_needs_the_users_sign_in(google):
    setup, env, install, folder = google
    assert setup.state()["agents"]["antigravity"]["status"] == "missing"
    job = install()
    assert job["state"] == "done", job["error"]
    assert os.listdir(folder) == ["agy"]
    assert setup.state()["agents"]["antigravity"] == {"status": "signed_out", "version": "1.6.4", "needs": ""}
    assert not setup.signed_in("antigravity")
    env["SIGNED"] = "true"
    assert setup.signed_in("antigravity")
    assert setup.state()["agents"]["antigravity"]["status"] == "ok"
    env["AGY_V"] = "1.5.0"
    assert setup.state()["agents"]["antigravity"]["status"] == "outdated"
    with pytest.raises(agent_setup.SetupError, match="already installed"):
        setup.install_antigravity()


@pytest.mark.parametrize("changes, code", [
    ({"sha512": "0" * 128}, "bad_checksum"),
    ({"sha512": ""}, "download_failed"),
    ({"url": "https://example.com/agy.tar.gz"}, "download_failed"),
])
def test_only_what_google_publishes_is_installed(google, changes, code):
    _, _, install, folder = google
    assert install(**changes)["error"]["code"] == code
    assert not folder.exists() or os.listdir(folder) == []
