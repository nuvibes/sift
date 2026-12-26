# SPDX-License-Identifier: AGPL-3.0-or-later
"""The model process's errors as bytes: a native library's wide-character lines beside the
worker's own records, each relayed as what it is."""

from __future__ import annotations

import io
from typing import Any

import pytest

from sift.kernel.ml import child as ml_child


class _Heard:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict[str, Any]]] = []

    def __getattr__(self, level: str) -> Any:
        return lambda event, **fields: self.lines.append((level, event, fields))


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> _Heard:
    heard = _Heard()
    monkeypatch.setattr(ml_child, "_CHILD_LOG", heard)
    return heard


def _wide(text: str) -> bytes:
    return text.encode("utf-16-le")


_RECORD = b'{"event": "ml.device.lost", "level": "error", "detail": "CUDA failure 999"}\n'


def test_a_record_after_a_wide_line_is_still_a_record(heard: _Heard) -> None:
    """A wide line's last NUL lands at the head of the next line when the pipe is split at its
    newlines; the record behind it keeps its own event."""
    said = _wide("CUDA failure 999: unknown error\r\n") + _RECORD
    ml_child.relay(io.BytesIO(said), 3)

    assert heard.lines == [
        ("warning", "ml.child.said", {"child_pid": 3, "line": "CUDA failure 999: unknown error"}),
        ("error", "ml.device.lost", {"child_pid": 3, "detail": "CUDA failure 999"}),
    ]


def test_wide_lines_in_a_row_read_as_their_words(heard: _Heard) -> None:
    said = _wide("Fatal Python error: Aborted\r\n") + _wide("Current thread 0x1\r\n")
    ml_child.relay(io.BytesIO(said), 3)

    assert [fields["line"] for _, _, fields in heard.lines] == [
        "Fatal Python error: Aborted",
        "Current thread 0x1",
    ]


def test_a_line_with_a_byte_order_mark_is_read_as_wide(heard: _Heard) -> None:
    ml_child.relay(io.BytesIO(b"\xff\xfe" + _wide("onnxruntime said this\r\n")), None)

    assert heard.lines == [
        ("warning", "ml.child.said", {"child_pid": None, "line": "onnxruntime said this"})
    ]


def test_a_marked_line_with_no_latin_letter_is_read_as_its_words(heard: _Heard) -> None:
    """Only its mark says it is wide: no letter of it holds the NUL a Latin one does."""
    words = "\u30e1\u30e2\u30ea\u4e0d\u8db3"
    ml_child.relay(io.BytesIO(b"\xff\xfe" + _wide(words + "\n") + _RECORD), 3)

    assert heard.lines == [
        ("warning", "ml.child.said", {"child_pid": 3, "line": words}),
        ("error", "ml.device.lost", {"child_pid": 3, "detail": "CUDA failure 999"}),
    ]


def test_bytes_that_are_neither_are_passed_on_escaped_never_dropped(heard: _Heard) -> None:
    ml_child.relay(io.BytesIO(b"half a \xe9 letter\n"), 3)

    assert heard.lines == [
        ("warning", "ml.child.said", {"child_pid": 3, "line": "half a \\xe9 letter"})
    ]
