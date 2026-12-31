"""The file changes an external agent asks to make, as a person reads them.

An agent asking permission to edit sends each change as the old and the new text.
`edit_preview` turns them into what the approval dialog shows: per file, the passages
before and after, with the words that differ marked. Pure functions, no I/O.

There are no line numbers: an agent may send only a fragment of the file, whose first
line is not the file's.
"""

from __future__ import annotations

import difflib
import os
import re

from .text_diff import line_diff

_TOKEN = re.compile(r"\w+|\s+|[^\w\s]")
#: Longer passages are shown without marked words: comparing them would hold the window.
MAX_TOKENS = 1500
#: Below this likeness the passage was rewritten, and marks would only be noise.
MIN_LIKENESS = 0.4


def _segments(tokens: list[str], ranges: list[tuple[int, int]]) -> list[dict]:
    result, at = [], 0
    for start, end in ranges:
        if start > at:
            result.append({"text": "".join(tokens[at:start]), "changed": False})
        if end > start:
            result.append({"text": "".join(tokens[start:end]), "changed": True})
        at = end
    if at < len(tokens):
        result.append({"text": "".join(tokens[at:]), "changed": False})
    return result


def mark_words(before: str, after: str) -> tuple[list[dict], list[dict]]:
    """Both passages as ``{"text", "changed"}`` segments, whose texts join to the passage."""
    a, b = _TOKEN.findall(before), _TOKEN.findall(after)
    if a and b and max(len(a), len(b)) <= MAX_TOKENS:
        matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
        if matcher.ratio() >= MIN_LIKENESS:
            changed = [op for op in matcher.get_opcodes() if op[0] != "equal"]
            return (_segments(a, [(op[1], op[2]) for op in changed]),
                    _segments(b, [(op[3], op[4]) for op in changed]))
    return _segments(a, []), _segments(b, [])


def shown_path(path: str, folder: str) -> str:
    """*path* from *folder* when it is inside it; the whole path when it is not."""
    full = os.path.normpath(os.path.join(folder, path))
    try:
        relative = os.path.relpath(full, folder)
    except ValueError:  # another drive on Windows
        return full
    outside = relative == os.pardir or relative.startswith(os.pardir + os.sep)
    return full if outside else relative.replace(os.sep, "/")


def edit_preview(diffs: list[dict], folder: str) -> list[dict]:
    """``[{"path", "created", "passages": [{"before", "after"}]}]``, one entry per file."""
    files: dict[str, dict] = {}
    for diff in diffs:
        path = shown_path(diff["path"], folder)
        entry = files.setdefault(path, {"path": path, "created": diff["old_text"] is None, "passages": []})
        old, new = (diff["old_text"] or "").splitlines(), (diff["new_text"] or "").splitlines()
        for a_start, a_end, b_start, b_end in line_diff(old, new).blocks:
            before, after = mark_words("\n".join(old[a_start - 1:a_end]), "\n".join(new[b_start - 1:b_end]))
            entry["passages"].append({"before": before, "after": after})
    return list(files.values())
