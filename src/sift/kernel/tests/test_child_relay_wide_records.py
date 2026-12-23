# SPDX-License-Identifier: AGPL-3.0-or-later
"""A record the model process writes in UTF-16 is relayed as that record."""

from __future__ import annotations

import io

import pytest

from sift.kernel.ml import child as ml_child
from sift.kernel.tests.test_child_relay_text import _Heard, _wide

_RECORD = '{"event": "ml.device.lost", "level": "error", "detail": "CUDA failure 999"}'
_RELAYED = ("error", "ml.device.lost", {"child_pid": 3, "detail": "CUDA failure 999"})


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> _Heard:
    heard = _Heard()
    monkeypatch.setattr(ml_child, "_CHILD_LOG", heard)
    return heard


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
@pytest.mark.parametrize("mark", [b"", b"\xff\xfe"])
def test_a_wide_record_is_the_record_it_holds(heard: _Heard, mark: bytes, ending: str) -> None:
    ml_child.relay(io.BytesIO(mark + _wide(_RECORD + ending)), 3)

    assert heard.lines == [_RELAYED]


def test_wide_and_plain_records_in_turn_are_each_relayed_whole(heard: _Heard) -> None:
    plain = _RECORD.encode() + b"\n"
    wide = _wide(_RECORD + "\r\n")
    ml_child.relay(io.BytesIO(plain + wide + plain + wide + wide), 3)

    assert heard.lines == [_RELAYED] * 5


def test_a_record_behind_wide_words_with_no_line_end_is_still_that_record(heard: _Heard) -> None:
    ml_child.relay(io.BytesIO(_wide("CUDA failure 999") + _RECORD.encode() + b"\n"), 3)

    assert heard.lines == [
        ("warning", "ml.child.said", {"child_pid": 3, "line": "CUDA failure 999"}),
        _RELAYED,
    ]
