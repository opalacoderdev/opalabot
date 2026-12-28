"""`create_pptx_file` writes the slides it is given."""

import asyncio
import inspect

import pytest
from pptx import Presentation

from opalabot import tools


def _create(monkeypatch, folder, slides_json, **kwargs):
    monkeypatch.setattr(tools, "_resolve_path", lambda path: str(folder / path))
    block = tools.create_pptx_file
    function = getattr(block, "_func", None) or getattr(block, "func", None) or block
    result = inspect.unwrap(function)("deck.pptx", slides_json, **kwargs)
    return asyncio.run(result) if inspect.isawaitable(result) else result


def _texts(path):
    return [[shape.text_frame.text for shape in slide.placeholders] for slide in Presentation(str(path)).slides]


def test_the_slides_are_written(tmp_path, monkeypatch):
    message = _create(monkeypatch, tmp_path, '[{"title": "Plan", "bullets": ["One", "Two"]}]', title="Deck")
    assert "Successfully created" in message
    assert _texts(tmp_path / "deck.pptx") == [["Deck", ""], ["Plan", "One\nTwo"]]


def test_backslashes_in_valid_json_are_kept(tmp_path, monkeypatch):
    _create(monkeypatch, tmp_path, r'[{"title": "C:\\temp", "bullets": ["\\theta and \\nabla"]}]')
    assert _texts(tmp_path / "deck.pptx") == [[r"C:\temp", r"\theta and \nabla"]]


def test_newlines_written_as_text_between_the_items_are_repaired(tmp_path, monkeypatch):
    _create(monkeypatch, tmp_path, r'[\n{"title": "Plan"}\n]')
    assert _texts(tmp_path / "deck.pptx")[0][0] == "Plan"


def test_invalid_json_names_the_argument_and_writes_nothing(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="slides_json is not valid JSON"):
        _create(monkeypatch, tmp_path, '[{"title": ')
    assert not (tmp_path / "deck.pptx").exists()
