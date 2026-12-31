# SPDX-License-Identifier: AGPL-3.0-or-later
"""A failed job's stored error, said in plain words by its kind; the tool's text never reaches them."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel import fetch
from sift.kernel.ingress import Reason
from sift.kernel.jobs.failure_words import (
    KINDS,
    OTHERWISE,
    VERDICT_WORDS,
    format_refused,
    in_one_line,
    in_plain_words,
    kind_of,
    tools_words,
    why_left_out,
)
from sift.kernel.jobs.recovery import _INTERRUPTED
from sift.kernel.jobs.worker_pool import _NO_HANDLER
from sift.kernel.subprocess import NEVER_STARTED
from sift.kernel.tests.test_fetch import FAILURES, FakeResponse, FakeSession, Unreached
from sift.slices.library_roots import jobs, walking
from sift.slices.library_roots.walking import RootUnreachable

#: Stored errors in the shapes the queue keeps them, each with the kind it is.
STORED = [
    (
        "FFmpegError: ffmpeg.exe failed: [webp @ 0000028cd1b34ac0] image data not found",
        "unreadable",
    ),
    (
        "this file could not be decoded (ffmpeg.exe failed: [webp @ 01ab] image data not found",
        "unreadable",
    ),
    ("this file could not be decoded (no frame came out)", "unreadable"),
    ("this file couldn't be decoded (no frame came out)", "unreadable"),
    (
        "FFmpegError: ffmpeg.exe failed: [h264 @ 01ab] Invalid NAL unit size (1088342112 > 21767).",
        "unreadable",
    ),
    (
        "FileNotFoundError: [WinError 2] The system cannot find the file specified: 'X:\\a.mp4'",
        "missing",
    ),
    ("NoReadableCopy: none of the 1 known copies of this file could be opened.", "missing"),
    ("PermissionError: [WinError 5] Access is denied: 'X:\\library\\a.mp4'", "refused-write"),
    ("OSError: [Errno 28] No space left on device", "disk-full"),
    ("OperationalError: database is locked", "database-busy"),
    ("TookTooLong: 'ffmpeg.exe' took too long and was stopped", "took-too-long"),
    ("Waiting for space: the disk Sift keeps its cache on is full.", "waiting-for-space"),
    ("none of the 2 known copies of this file is where it was.", "missing"),
    (f"FFmpegError: ffmpeg.exe failed: {NEVER_STARTED}", "never-started"),
    (_INTERRUPTED, "restarted"),
    (_NO_HANDLER, "retired"),
    (jobs.STOPPED_ANSWERING, "stopped-answering"),
]


@pytest.mark.parametrize(("error", "kind"), STORED)
def test_each_stored_error_is_said_by_its_kind(error: str, kind: str) -> None:
    found = kind_of(error)
    assert found is not None
    assert found.name == kind
    assert in_plain_words(error) == found.words


#: Each way a download fails, by the kind its words are.
_DOWNLOADS = {
    fetch.REFUSED: "connection-refused",
    fetch.UNREACHED: "unreached",
    fetch.NOT_FOUND: "name-not-found",
    fetch.NO_ANSWER: "no-answer",
    fetch.UNTRUSTED: "untrusted",
    fetch.PROXY: "proxy",
    fetch.DROPPED: "dropped",
}


@pytest.mark.parametrize(("error", "why"), FAILURES)
async def test_a_download_that_failed_is_said_by_its_kind(
    error: BaseException, why: str, tmp_path: Path
) -> None:
    with pytest.raises(fetch.FetchFailed) as failed:
        await fetch.fetch_resumable(
            "https://models.example.test/m",
            tmp_path / "m.part",
            what="detector model",
            session_factory=lambda: Unreached(error),
        )
    found = kind_of(
        f"WeightError: {failed.value} Or copy the file to the computer running Sift yourself."
    )
    assert found is not None
    assert found.name == _DOWNLOADS[why]


@pytest.mark.parametrize(
    "words",
    [
        "ClientOSError: [Errno 13] Permission denied",
        "ClientConnectorError: [Errno 2] No such file or directory",
        "ClientOSError: [Errno 28] No space left on device",
    ],
)
def test_the_clients_words_after_a_download_sentence_never_change_its_kind(words: str) -> None:
    sentence = "Sift couldn't download the detector model. the connection to files.test dropped."
    assert (kind_of(f"WeightError: {sentence} {words}") or KINDS[0]).name == "dropped"


def test_a_certificate_out_of_date_says_the_clock_and_no_other_refusal_does() -> None:
    def said(because: str) -> str:
        why = fetch.UNTRUSTED.format(host="files.test", because=because)
        return in_plain_words(f"The detector model couldn't be downloaded: {why}")

    assert "clock" in said(fetch.OUT_OF_DATE)
    for because in (fetch.UNKNOWN_ISSUER, fetch.WRONG_NAME, fetch.SAYS_NO_MORE):
        assert "clock" not in said(because)
        assert "security software" not in said(because)


async def test_a_refused_download_and_one_that_arrived_damaged_are_said_by_their_kinds(
    tmp_path: Path,
) -> None:
    with pytest.raises(fetch.FetchFailed) as failed:
        await fetch.fetch_resumable(
            "https://models.example.test/m",
            tmp_path / "m.part",
            session_factory=lambda: FakeSession(FakeResponse(503, b"")),
        )
    assert (kind_of(f"AccelError: {failed.value}") or KINDS[0]).name == "server-refused"
    for stored in (
        "WeightError: The reader model came in damaged, so it was removed.",
        "AccelError: The onnxruntime package came in damaged. Nothing was installed.",
    ):
        assert (kind_of(stored) or KINDS[0]).name == "arrived-damaged"


@pytest.mark.parametrize(
    "why", ["No such file or directory", "Access is denied", "The network path was not found"]
)
async def test_a_library_folder_that_did_not_answer_is_said_as_one_whatever_the_reason(
    why: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(jobs, "_root_answer", lambda _: OSError(2, why))
    with pytest.raises(RootUnreachable) as raised:
        await jobs._walk_for_scan(cast(Any, None), "root", tmp_path, tmp_path, None)
    said = str(raised.value)
    assert said.startswith("Waiting to reconnect to the library folder") and why in said
    assert raised.value.retry_in == walking.ROOT_WAIT, "held, not failed: it asks again"


def test_an_error_no_kind_knows_says_the_tool_failed_and_where_its_words_are() -> None:
    assert kind_of("ValueError: the query needs exactly one marker") is None
    assert in_plain_words("ValueError: the query needs exactly one marker") == OTHERWISE


@pytest.mark.parametrize(
    "sentence",
    [
        "The Swap lost its connection.",
        "That folder isn't inside one you gave Sift.",
        "  The Stash copy has gone. Read the database again.\n",
    ],
)
def test_a_handler_s_own_sentence_is_said_as_it_was_written(sentence: str) -> None:
    """A handler that gave up wrote its words for a person (`JobFailedPermanently`), stored with no
    kind's name in front; only an exception's or a tool's text is said as the tool failing."""
    assert kind_of(sentence) is None
    assert in_plain_words(sentence) == sentence.strip()


def test_an_exception_s_text_is_never_said_as_written() -> None:
    assert (
        in_plain_words("FFmpegError: 'ffmpeg.exe' failed with exit code 1: bad option") == OTHERWISE
    )
    assert in_plain_words("sift.kernel.subprocess.ToolFailed: oops") == OTHERWISE
    assert in_plain_words("   ") == OTHERWISE


def test_how_a_failure_is_stored_tells_a_handler_s_sentence_from_an_exception() -> None:
    from sift.kernel.jobs import JobFailedPermanently
    from sift.kernel.jobs.job_line import stored

    said = "The codes didn't match, so Sift didn't send anything."
    assert in_plain_words(stored(JobFailedPermanently(said))) == said
    assert in_plain_words(stored(RuntimeError("the handler broke"))) == OTHERWISE


def test_a_sentence_for_a_person_is_stored_alone_whether_or_not_it_is_retried() -> None:
    from sift.kernel.jobs import JobFailedPermanently
    from sift.kernel.jobs.job_line import stored
    from sift.kernel.jobs.retrying import cannot_change
    from sift.kernel.library_write import LibraryWriteRefused
    from sift.slices.media_edit.refusals import ProductionFailed

    said = "That folder is read-only, so Sift can't write in the folder."
    refused = LibraryWriteRefused(said)
    assert (
        stored(refused) == in_one_line(stored(refused)) == in_plain_words(stored(refused)) == said
    )
    assert not cannot_change(refused) and not isinstance(refused, JobFailedPermanently)

    failed = ProductionFailed("Sift can't cut a file in that format.")
    assert stored(failed) == in_plain_words(stored(failed)) == str(failed)
    assert isinstance(failed, JobFailedPermanently)


def test_a_tool_refused_as_a_launcher_is_said_whole_and_never_retried() -> None:
    """Whatever error a feature wrapped it in, the row says the sentence and no retry is spent."""
    from sift.kernel import media, subprocess
    from sift.kernel.jobs.job_line import stored
    from sift.kernel.jobs.retrying import cannot_change

    refused = subprocess._launcher("ffmpeg")
    wrapped = media.FFmpegError(str(refused))
    for error in (refused, wrapped):
        assert cannot_change(error)
        assert in_plain_words(stored(error)) == str(refused)
    assert not cannot_change(media.FFmpegError("the handler broke"))


def test_no_plain_words_carry_a_tool_name_an_address_or_a_bracket() -> None:
    for words in [*(one.words for one in KINDS), OTHERWISE]:
        assert words.endswith(".")
        assert words[0].isupper()
        for token in ("ffmpeg", "Error", "[", "0x", "@"):
            assert token not in words


#: The source tree's features, where every pass that gives up on a file writes its code.
_SLICES = Path(__file__).resolve().parents[2] / "slices"

#: A code written as a literal where a pass gives up: `code="no_picture"`.
_WRITTEN_CODE = re.compile(r'code="([a-z_]+)"')


def test_every_code_a_pass_gives_up_with_has_words_of_its_own() -> None:
    """A code with no line here is said by its stored reason's KIND, which is the fallback and not
    the design: the gate's every reason, and every code a pass writes as a literal where it gives
    up, has its own sentence. Read out of the source so a new code is caught the day it is written.
    """
    written: set[str] = set()
    for path in _SLICES.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "tests" not in path.parts and ("record_verdict" in text or "_give_up" in text):
            written.update(_WRITTEN_CODE.findall(text))
    assert {"no_copy", "no_frame_decoded", "no_picture"} <= written, "the scan read nothing"
    missing = ({reason.value for reason in Reason} | {"no_frame"} | written) - set(VERDICT_WORDS)
    assert missing == set(), f"no words for {sorted(missing)}"


def test_a_left_out_file_is_said_by_its_code_and_never_by_the_tools_text() -> None:
    stored = (
        "this file could not be decoded (ffmpeg.exe failed: [h264 @ 01ab] Invalid NAL unit size)"
    )
    assert why_left_out("not_decodable", stored) == "Sift couldn't open the file."
    # A code nobody has worded yet is said by the stored reason's kind, never by the reason.
    assert why_left_out("a_new_code", stored) == in_plain_words(stored)
    assert "ffmpeg" not in why_left_out("a_new_code", stored)
    for words in VERDICT_WORDS.values():
        assert words.endswith(".")
        assert words[0].isupper()
        for token in ("ffmpeg", "Error", "[", "0x", "@", "_"):
            assert token not in words


def test_an_exceptions_own_text_is_never_a_rows_one_line() -> None:
    """Stored under its class's name it was written for whoever chases the fault, and it may hold
    one of Sift's ids; so may a text too long to keep, whose start and that name were cut off."""
    old = "FolderIsGone: folder 01HX00000000000000000000B3 was removed before its scan ran"
    assert (kind_of(old) or KINDS[0]).name == "folder-removed"
    for stored in (
        "Unreadable: row 01HX00000000000000000000B3 has no name",
        "sift.kernel.subprocess.ToolFailed: oops",
        "the tool said\nKeyError: 'root_id'",
        "(truncated) ...ows/a/b.mp4 in 01HX00000000000000000000B3",
    ):
        assert in_one_line(stored) == OTHERWISE == in_plain_words(stored.splitlines()[-1])


def test_a_stored_error_in_full_leaves_out_its_name_and_every_id() -> None:
    said = tools_words("Unreadable: row 01HX00000000000000000000B3 has no name")
    assert said == "row (id) has no name"
    assert tools_words("ffmpeg said\nexit code 69") == "ffmpeg said\nexit code 69"


def test_a_rows_one_line_is_the_kinds_words_or_the_tools_last_line() -> None:
    assert in_one_line("FileNotFoundError: gone") == in_plain_words("FileNotFoundError: gone")
    assert in_one_line("ffmpeg said\n  frame 12 \n\nexit code 69\n") == "exit code 69"
    assert in_one_line("") == OTHERWISE
    assert in_one_line("x" * 1000) == "x" * 1000, "the screen folds a long one, and can open it"


def test_a_library_folder_waited_on_and_one_that_failed_before_are_each_said_truly() -> None:
    waiting = kind_of("RootUnreachable: Waiting to reconnect to the library folder (gone). Nothing")
    failed = kind_of("the library folder did not answer (gone)")
    assert waiting is not None and waiting.name == "library-unreachable"
    assert (
        "Waiting to reconnect to the library folder. The scan continues automatically when it's back."
        in waiting.words
    )
    assert failed is not None and failed.name == "library-unreachable-failed"


def test_a_refused_format_is_named_wherever_its_name_is_known() -> None:
    code = "format_not_processed"
    named = "This version of Sift doesn't support the CineForm format."
    assert why_left_out(code, "rejected", "CineForm") == named
    assert why_left_out(code, "[cfhd @ 01] Codec (cfhd) not on whitelist") == named
    # What an import gave up with, and what a verdict keeps, are said as they were written.
    assert why_left_out(code, named) == named
    assert in_plain_words(f"Sift didn't import the file. {named}").endswith(named)
    assert in_one_line("FFmpegError: [cfhd @ 01] Codec (cfhd) not on whitelist") == named
    for unnamed in ("jpegxl_pipe", None):
        assert (
            why_left_out(code, "rejected", unnamed)
            == VERDICT_WORDS[code]
            == format_refused(unnamed)
        )
