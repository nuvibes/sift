# SPDX-License-Identifier: AGPL-3.0-or-later
"""Buffers for raw pixels: used again once nobody looks at them, and never before."""

from __future__ import annotations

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


def test_what_is_kept_stays_under_its_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_buffers, "KEPT_BYTES", 3 * SIZE)
    held = [media_buffers.buffer_of(SIZE) for _ in range(6)]
    del held
    media_buffers.buffer_of(4 * SIZE)
    assert sum(map(len, media_buffers._BUFFERS)) <= 4 * SIZE


def test_a_small_piece_keeps_nothing() -> None:
    assert len(media_buffers.buffer_of(100)) == 100
    assert media_buffers._BUFFERS == []
