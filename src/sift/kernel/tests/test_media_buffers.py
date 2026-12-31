# SPDX-License-Identifier: AGPL-3.0-or-later
"""Buffers for raw pixels: used again once nobody looks at them, and never before."""

from __future__ import annotations

import time
from collections.abc import Iterator

import numpy as np
import pytest

from sift.kernel import media_buffers

SIZE = 5 << 20


@pytest.fixture(autouse=True)
def emptied() -> Iterator[None]:
    media_buffers.empty_buffers()
    yield
    media_buffers.empty_buffers()


def _where(view: memoryview) -> int:
    return int(np.frombuffer(view, np.uint8).ctypes.data)


def test_a_buffer_nobody_looks_at_is_used_again_for_a_size_near_its_own() -> None:
    first = media_buffers.buffer_of(SIZE)
    at = _where(first)
    del first
    second = media_buffers.buffer_of(SIZE - 1000)
    assert len(second) == SIZE - 1000 and _where(second) == at
    # Half the size or less would keep a large buffer for a small picture.
    assert _where(media_buffers.buffer_of(SIZE // 3)) != at


def test_a_buffer_is_left_alone_while_an_array_cut_from_it_lives() -> None:
    view = media_buffers.buffer_of(SIZE)
    view[:4] = b"kept"
    piece = np.frombuffer(view.toreadonly()[:4], np.uint8).reshape(2, 2)[:1]
    del view
    media_buffers.buffer_of(SIZE)[:4] = b"over"
    assert piece.tobytes() == b"ke"


def test_a_buffer_only_an_array_holds_is_left_alone() -> None:
    held = np.frombuffer(media_buffers.buffer_of(SIZE), np.uint8)
    at = int(held.ctypes.data)
    assert _where(media_buffers.buffer_of(SIZE)) != at
    del held
    assert at in {_where(media_buffers.buffer_of(SIZE)) for _ in range(2)}


def test_buffers_are_let_go_once_idle_whoever_used_them(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_buffers, "_sweep", None)
    monkeypatch.setattr(media_buffers, "IDLE_SECONDS", 0.2)
    media_buffers.buffer_of(SIZE)
    assert len(media_buffers._BUFFERS) == 1
    for _ in range(100):
        if not media_buffers._BUFFERS:
            break
        time.sleep(0.05)
    assert media_buffers._BUFFERS == [] and media_buffers._sweep is None


def test_what_is_kept_stays_under_its_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_buffers, "KEPT_BYTES", 3 * SIZE)
    held = [media_buffers.buffer_of(SIZE) for _ in range(6)]
    del held
    media_buffers.buffer_of(4 * SIZE)
    assert sum(map(len, media_buffers._BUFFERS)) <= 4 * SIZE


def test_room_is_found_by_dropping_the_oldest_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_buffers, "KEPT_BYTES", 6 * SIZE)
    held = [media_buffers.buffer_of(SIZE) for _ in range(3)]
    newer = [_where(one) for one in held[1:]]
    del held
    media_buffers.buffer_of(4 * SIZE)
    kept = [int(np.frombuffer(one, np.uint8).ctypes.data) for one in media_buffers._BUFFERS]
    assert kept[:-1] == newer


def test_buffers_handed_out_since_are_looked_at_again_later(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    again: list[float] = []
    monkeypatch.setattr(media_buffers, "_sweep_in", again.append)
    media_buffers.buffer_of(SIZE)
    again.clear()
    media_buffers._swept()
    (left,) = again
    assert 0 < left <= media_buffers.IDLE_SECONDS
    assert len(media_buffers._BUFFERS) == 1


def test_a_small_piece_keeps_nothing() -> None:
    assert len(media_buffers.buffer_of(100)) == 100
    assert media_buffers._BUFFERS == []
