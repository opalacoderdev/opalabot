"""The stores close every connection they open, without waiting for the garbage collector."""

import gc
import sqlite3

import pytest

from opalabot import models_store, project
from opalabot.project import ProjectStore
from opalabot.user_memory import UserMemoryStore


@pytest.fixture
def opened(monkeypatch):
    """Every connection opened during the test, with the garbage collector off."""
    connections = []
    connect = sqlite3.connect

    def recording(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connections.append(connection)
        return connection

    monkeypatch.setattr(sqlite3, "connect", recording)
    gc.disable()
    yield connections
    gc.enable()


def _is_open(connection):
    try:
        connection.execute("SELECT 1")
        return True
    except sqlite3.ProgrammingError:
        return False


def test_the_project_store_leaves_nothing_open(tmp_path, opened):
    store = ProjectStore(str(tmp_path / "s.db"))
    store.list_projects()
    assert opened and not any(map(_is_open, opened))


def test_the_model_store_leaves_nothing_open(tmp_path, monkeypatch, opened):
    monkeypatch.setattr(models_store, "_resolve_db_path", lambda: tmp_path / "s.db")
    monkeypatch.setattr(models_store, "_MODELS_CACHE", None)
    models_store.load_models()
    assert opened and not any(map(_is_open, opened))


def test_the_user_memory_leaves_nothing_open(tmp_path, opened):
    memory = UserMemoryStore(str(tmp_path / "s.db"))
    entry = memory.add("Prefers short answers")
    assert [e["content"] for e in memory.list()] == ["Prefers short answers"]
    memory.remove(entry["id"])
    assert memory.list() == []
    assert opened and not any(map(_is_open, opened))


def test_a_failed_operation_is_rolled_back_and_closed(tmp_path, opened):
    path = str(tmp_path / "s.db")
    with project._transaction(path) as conn:
        conn.execute("CREATE TABLE t (x)")
    with pytest.raises(RuntimeError):
        with project._transaction(path) as conn:
            conn.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("stop")
    with project._transaction(path) as conn:
        assert conn.execute("SELECT count(*) FROM t").fetchone()[0] == 0
    assert not any(map(_is_open, opened))


def test_the_activity_connection_is_still_reused(tmp_path):
    store = ProjectStore(str(tmp_path / "s.db"))
    with store._activity_conn() as first:
        pass
    assert store._activity_conn() is first and _is_open(first)
    store.close_activity_connection()
    assert not _is_open(first)
