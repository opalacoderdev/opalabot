"""The edits of an external agent as the approval dialog shows them."""

import os

from opalabot.edit_preview import MAX_TOKENS, edit_preview, mark_words, shown_path

PROJECT = os.path.abspath(os.path.join(os.sep, "p"))


def joined(segments):
    return "".join(segment["text"] for segment in segments)


def test_only_the_changed_words_are_marked_and_no_text_is_lost():
    before, after = "medimos $f_i$ (radianos/token) por dia", "medimos $f_i$ (rad/token) por dia"
    old, new = mark_words(before, after)
    assert (joined(old), joined(new)) == (before, after)
    assert [s["text"] for s in old if s["changed"]] == ["radianos"]
    assert [s["text"] for s in new if s["changed"]] == ["rad"]


def test_a_rewritten_or_very_long_passage_has_no_marks():
    for before, after in [("alpha beta", "x, y; z"), ("w " * MAX_TOKENS, "w " * MAX_TOKENS + "end")]:
        for side, text in zip(mark_words(before, after), (before, after)):
            assert joined(side) == text and not any(s["changed"] for s in side)


def test_a_whole_file_shows_only_the_lines_that_change():
    path = os.path.join(PROJECT, "a.tex")
    [file] = edit_preview([{"path": path, "old_text": "1\r\ntwo\r\n3\r\n", "new_text": "1\ntwo!\n3\n"}], PROJECT)
    assert [(joined(p["before"]), joined(p["after"])) for p in file["passages"]] == [("two", "two!")]


def test_edits_of_one_file_are_together_and_a_new_file_is_created():
    edits = [{"path": "a.tex", "old_text": "x", "new_text": "y"}, {"path": "a.tex", "old_text": "z", "new_text": ""},
             {"path": "b.tex", "old_text": None, "new_text": "n\n"}]
    first, second = edit_preview(edits, PROJECT)
    assert (first["path"], first["created"], len(first["passages"])) == ("a.tex", False, 2)
    assert (second["path"], second["created"], second["passages"][0]["before"]) == ("b.tex", True, [])


def test_a_file_outside_the_project_keeps_its_whole_path():
    outside = os.path.join(os.path.dirname(PROJECT), "p2", "a.tex")
    assert shown_path(outside, PROJECT) == outside
    assert shown_path(os.path.join(PROJECT, "sub", "a.tex"), PROJECT) == "sub/a.tex"
