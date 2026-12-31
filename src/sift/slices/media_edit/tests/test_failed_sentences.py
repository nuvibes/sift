# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a failed edit or compression says in the Failed list: one whole sentence, and whether the
task runs again."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.kernel.jobs import JobFailedPermanently, held_for
from sift.kernel.jobs.failure_words import in_one_line, in_plain_words
from sift.kernel.jobs.job_line import stored
from sift.kernel.jobs.retrying import ROOM_WAIT, WaitingForSpace
from sift.kernel.media import FFmpegError
from sift.slices.media_edit import jobs, missed
from sift.slices.media_edit.refusals import ProductionFailed

pytestmark = pytest.mark.anyio

SOURCES = [Path(jobs.__file__), Path(missed.__file__)]


def _raised(source: str) -> list[str]:
    """Every sentence `ProductionFailed` is raised with, its pieces joined."""
    found = []
    for call in re.findall(r"raise ProductionFailed\((.*?)\)(?: from \w+)?\n", source, re.S):
        pieces = re.findall(r'"((?:[^"\\]|\\.)*)"', call)
        found.append("".join(pieces) if pieces else str(getattr(jobs, call.strip())))
    return found


def test_every_failure_is_one_whole_sentence_shown_as_written() -> None:
    said = [one for path in SOURCES for one in _raised(path.read_text(encoding="utf-8"))]
    assert len(said) == 12, "a failure was added or removed: read its sentence here"
    for sentence in said:
        assert re.fullmatch(r"[A-Z].*\.", sentence), sentence
        failed = ProductionFailed(sentence)
        assert isinstance(failed, JobFailedPermanently)
        assert stored(failed) == in_plain_words(sentence) == in_one_line(sentence) == sentence


async def _tool_says(monkeypatch: pytest.MonkeyPatch, words: str) -> BaseException:
    async def refuses(argv: list[str], **_: Any) -> bytes:
        raise FFmpegError(words)

    monkeypatch.setattr(jobs, "run_tool", refuses)
    with pytest.raises(Exception) as raised:
        await jobs._run(["ffmpeg"])
    return raised.value


async def test_a_disk_that_fills_while_the_file_is_written_is_waited_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    full = await _tool_says(monkeypatch, "ffmpeg failed: No space left on device")
    assert isinstance(full, WaitingForSpace) and held_for(full) == ROOM_WAIT
    assert str(full) == "The disk is full. This task continues when you free up disk space."
    # The tool's own words are never passed off as a sentence for a person.
    other = await _tool_says(monkeypatch, "ffmpeg failed: no such filter")
    assert stored(other) == "FFmpegError: ffmpeg failed: no such filter"


async def test_a_copy_with_every_name_taken_says_which_file_is_in_the_way() -> None:
    async def taken(*_: Any, **__: Any) -> bool:
        return True

    staged = SimpleNamespace(filename="clip-8MB.mp4", asset_id="a", location_id="l")
    with pytest.raises(ProductionFailed) as raised:
        await missed.renamed_for_its_size(
            cast(Any, SimpleNamespace(name_taken_beside=taken)),
            cast(Any, staged),
            size=30_000_000,
            actor=cast(Any, None),
        )
    assert str(raised.value) == (
        "A file called \u2018clip-30MB.mp4\u2019 already exists in the same "
        "folder. Rename or move it, then compress the original again."
    )
