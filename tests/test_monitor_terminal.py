"""A click opens OpalaBot in a terminal window of its own when the install has no
desktop window (monitors/terminal.py, --chat)."""

import asyncio
import base64
import subprocess
import sys
import types

import pytest

from opalabot import cli
from opalabot import terminal as T
from opalabot.monitors import terminal
from opalabot.project import ProjectStore


@pytest.fixture(autouse=True)
def plain_environment(monkeypatch):
    monkeypatch.delenv("OPALABOT_HOME", raising=False)
    monkeypatch.delenv("TERMINAL", raising=False)


def _found(monkeypatch, *names):
    monkeypatch.setattr(terminal.shutil, "which", lambda name: f"/bin/{name}" if name in names else None)


def test_linux_prefers_the_users_terminal_then_the_desktops(monkeypatch):
    _found(monkeypatch, "xterm", "gnome-terminal", "x-terminal-emulator")
    assert terminal.linux_argv(["opala", "a b"]) == ["/bin/x-terminal-emulator", "-e", "opala", "a b"]
    monkeypatch.setenv("TERMINAL", "gnome-terminal")
    assert terminal.linux_argv(["opala"]) == ["gnome-terminal", "--", "opala"]


def test_linux_without_a_terminal_says_so(monkeypatch):
    _found(monkeypatch)
    with pytest.raises(terminal.TerminalError, match="TERMINAL"):
        terminal.linux_argv(["opala"])


def test_wsl_runs_without_a_shell_and_keeps_quotes(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(terminal.wsl, "powershell", lambda: "powershell.exe")
    argv = terminal.wsl_argv(["opala", "--project=it's & $HOME"], "/my dir")
    script = base64.b64decode(argv[-1]).decode("utf-16-le")
    assert '\'-d Ubuntu --cd "/my dir" --exec opala "--project=it\'\'s & $HOME"\'' in script


def test_wsl_finds_the_distribution_without_the_variable(monkeypatch):
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.setattr(terminal.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(stdout="\\\\wsl.localhost\\Debian\\\n"))
    assert terminal._wsl_distribution() == "Debian"


def test_mac_quotes_for_the_shell_and_for_applescript():
    script = terminal.mac_argv(["opala", 'a "b"'], "/my dir")[2]
    assert script == 'tell application "Terminal" to do script "cd \'/my dir\' && opala \'a \\"b\\"\'"'


def test_the_data_folder_travels_in_the_command(monkeypatch):
    monkeypatch.setenv("OPALABOT_HOME", "/data")
    assert terminal._with_data_folder(["opala"]) == ["env", "OPALABOT_HOME=/data", "opala"]


@pytest.mark.skipif(sys.platform != "linux", reason="the Linux path")
def test_an_emulator_that_fails_is_reported(monkeypatch, tmp_path):
    from opalabot.monitors import tray

    monkeypatch.setattr(terminal.wsl, "is_wsl", lambda: False)
    monkeypatch.setattr(tray, "graphical_environment", lambda: {})
    monkeypatch.setattr(terminal, "linux_argv", lambda command: ["/bin/sh", "-c", "exit 3"])
    with pytest.raises(terminal.TerminalError, match="exit code 3"):
        terminal.open_terminal(["opala"], str(tmp_path))
    monkeypatch.setattr(tray, "graphical_environment", lambda: None)
    with pytest.raises(terminal.TerminalError, match="graphical session"):
        terminal.open_terminal(["opala"])


def test_chat_option_opens_that_chat_or_fails(tmp_path, monkeypatch):
    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    store.create(name="p", mode="auto", model="", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "One")
    store.create_chat("p", "c2", "Two")
    args = cli.build_parser().parse_args(["--project=p", "--chat=c1"])
    assert asyncio.run(cli.resolve_project(store, args, pick=True)).current_chat_id == "c1"
    args = cli.build_parser().parse_args(["--project=p", "--chat=gone"])
    monkeypatch.setattr(T, "error", lambda msg: None)
    with pytest.raises(T.AppExit):
        asyncio.run(cli.resolve_project(store, args, pick=True))


def test_chat_without_a_project_is_a_usage_error():
    run = subprocess.run([sys.executable, "-m", "opalabot.cli", "--chat", "c1"], capture_output=True, text=True)
    assert run.returncode == 2 and "--chat needs --project" in run.stderr


def test_chat_is_for_the_terminal():
    run = subprocess.run([sys.executable, "-m", "opalabot.cli", "--project", "p", "--chat", "c1"],
                         capture_output=True, text=True)
    assert run.returncode == 2 and "--cli" in run.stderr


@pytest.fixture
def no_window(monkeypatch, tmp_path):
    from opalabot.monitors import service

    opened = []
    monkeypatch.setattr(service, "has_window_build", lambda: False)
    monkeypatch.setattr(terminal, "open_terminal", lambda command, cwd="": opened.append((command, cwd)))
    return opened


def test_without_a_window_build_a_click_opens_the_chat_in_a_terminal(tmp_path, monkeypatch, no_window):
    from opalabot import project as project_module
    from opalabot.monitors import service
    from opalabot.monitors.store import MonitorStore

    store = ProjectStore(db_path=str(tmp_path / "s.db"))
    store.create(name="p", mode="auto", model="", project_name="P", project_path=str(tmp_path))
    store.create_chat("p", "c1", "One")
    monkeypatch.setattr(project_module, "ProjectStore", lambda: store)
    monitors = MonitorStore(str(tmp_path / "m.db"))

    assert service.open_chat(monitors, "p", "c1") == {"launched": True}
    command, folder = no_window[0]
    assert command[-3:] == ["--cli", "--project=p", "--chat=c1"] and folder == str(tmp_path)
    service.open_chat(monitors, "", "", view="monitors")
    assert no_window[1][0][-3:] == ["monitors", "list", "--wait"]
    with pytest.raises(ValueError, match="gone"):
        service.open_chat(monitors, "gone", "c1")
    assert monitors.take_open_request() is None


def test_a_running_window_gets_the_chat_even_then(tmp_path, no_window):
    import os

    from opalabot.monitors import service
    from opalabot.monitors.store import MonitorStore

    monitors = MonitorStore(str(tmp_path / "m.db"))
    monitors.touch_host("gui", os.getpid(), "p", "/p")
    assert service.open_chat(monitors, "p", "c1") == {"launched": False}
    assert not no_window and monitors.take_open_request()["chat_id"] == "c1"


def test_a_click_that_opens_nothing_is_notified(tmp_path, monkeypatch, no_window):
    from opalabot.monitors import notify, tray
    from opalabot.monitors.store import MonitorStore

    def fail(command, cwd=""):
        raise terminal.TerminalError("no emulator")

    sent = []
    monkeypatch.setattr(terminal, "open_terminal", fail)
    monkeypatch.setattr(notify, "default_notifier",
                        lambda: types.SimpleNamespace(send=lambda *args: sent.append(args)))
    result = tray.open_window(MonitorStore(str(tmp_path / "m.db")))
    assert result["launched"] is False and "no emulator" in sent[0][1]
