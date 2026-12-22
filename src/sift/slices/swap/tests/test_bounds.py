# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a partner can make this side hold or show: numbers, sizes, growth, text, and the staging
folder left behind.

A partner past the code is still only another install whose Sift could be anybody's build. So every
number it sends is finite, a file's size is one a real file reaches, the files of a swap grow past
their offered sizes by no more than stripping them can, every text a screen shows of it is clean,
and what a session staged and no manifest names is gone at the next start.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from sift.slices.swap import frames, transfer
from sift.slices.swap.frames import ProtocolError
from sift.slices.swap.models import (
    MAX_FILE_SIZE,
    Diff,
    Offer,
    OfferedFace,
    OfferedFaces,
    OfferedFile,
    OfferedPerson,
    OfferedSite,
    OfferedSong,
)
from sift.slices.swap.receiving import _checked_header, _Receiving, swap_growth
from sift.slices.swap.session import SwapSessions
from sift.slices.swap.staging import sweep as _sweep
from sift.slices.swap.transfer import CHUNK_SIZE
from sift.testing.eventually import EVENTUALLY_SECONDS

_FILE: dict[str, Any] = {"key": "k", "size": 1, "identity": "i", "kind": "video", "title": "t"}


@pytest.mark.unit
@pytest.mark.parametrize("text", ['{"a":NaN}', '{"a":Infinity}', '{"a":-Infinity}', '{"a":1e400}'])
def test_a_number_that_is_not_finite_is_refused_as_it_is_read(text: str) -> None:
    with pytest.raises(ProtocolError, match="isn't JSON"):
        frames._loads(text)
    assert frames._loads('{"a":1.5e3}') == {"a": 1500.0}


@pytest.mark.unit
def test_a_shape_read_from_a_peer_takes_no_number_that_is_not_finite() -> None:
    for quality in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError):
            OfferedFace(digest="d", quality=quality, vector="v")
    assert OfferedFace(digest="d", quality=0.5, vector="v").quality == 0.5


@pytest.mark.unit
def test_a_file_offered_past_the_largest_a_swap_moves_is_refused() -> None:
    assert OfferedFile.model_validate({**_FILE, "size": MAX_FILE_SIZE}).size == MAX_FILE_SIZE
    with pytest.raises(ValidationError):
        OfferedFile.model_validate({**_FILE, "size": MAX_FILE_SIZE + 1})


@pytest.mark.unit
def test_every_text_of_the_partners_a_screen_shows_is_read_clean() -> None:
    hidden = "\u202e\u200b\x07"
    offered = OfferedFile.model_validate(
        {
            **_FILE,
            "title": f"clip{hidden}.mp4",
            "name": f"a{hidden}b.mp4",
            "site": f"Site{hidden}",
            "username": hidden,
        }
    )
    assert (offered.title, offered.name, offered.site, offered.username) == (
        "clip.mp4",
        "ab.mp4",
        "Site",
        None,
    )
    person = OfferedPerson(
        name=f"Ann{hidden}", aliases=[f"A{hidden}", hidden], boxes=[f"box{hidden}1"]
    )
    assert (person.name, person.aliases, person.boxes) == ("Ann", ["A"], ["box1"])
    song = OfferedSong(name=f"Song{hidden}", artists=[f"One{hidden}", hidden])
    assert (song.name, song.artists) == ("Song", ["One"])
    assert OfferedSite(name=f"S{hidden}ite").name == "Site"
    faces = OfferedFaces(recognizer=f"model{hidden}-a", dimension=4)
    assert faces.recognizer == "model-a"
    # A name with nothing left to show is not a name.
    for refused in (
        lambda: OfferedPerson(name=hidden),
        lambda: OfferedSite(name=hidden),
        lambda: OfferedSong(name=hidden),
        lambda: OfferedFile.model_validate({**_FILE, "title": hidden}),
    ):
        with pytest.raises(ValidationError):
            refused()


@pytest.mark.unit
def test_a_file_header_grows_past_its_offer_by_no_more_than_stripping_can() -> None:
    offered = 10 * 1024**2
    header = {"size": transfer.strip_limit(offered), "chunk_size": CHUNK_SIZE, "version": "v" * 64}
    assert _checked_header(header, offered)[0] == transfer.strip_limit(offered)
    with pytest.raises(ProtocolError, match="past what was offered"):
        _checked_header({**header, "size": transfer.strip_limit(offered) + 1}, offered)
    with pytest.raises(ProtocolError, match="past what was offered"):
        _checked_header({**header, "size": transfer.strip_limit(0) + 1}, 0)


@pytest.mark.unit
def test_the_files_of_a_swap_grow_past_their_offers_by_one_strips_room_all_told() -> None:
    """Each file may grow by what a stream copy can need, but a swap of many files does not get
    that room once per file."""
    receiving = _Receiving.__new__(_Receiving)
    wanted = 100 * 1024**2
    receiving.growth_left = swap_growth(wanted)
    each = transfer.strip_limit(1024**2) - 1024**2
    taken = 0
    with pytest.raises(ProtocolError, match="all told"):
        for _ in range(1000):
            receiving._charged(each)
            taken += each
    assert taken <= swap_growth(wanted) < taken + each
    receiving._charged(-5)  # smaller than offered costs nothing
    receiving._charged(0)


@pytest.mark.unit
def test_what_no_manifest_names_is_swept_from_staging_and_the_rest_kept(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    kept = staging / "01HSESSION" / "abc.part"
    gone = [
        staging / "01HSESSION" / "def.part",
        staging / "01HOTHER" / "ghi.part",
        staging / "outgoing" / "01HSENT" / "a.strip" / "x.mp4",
    ]
    for one in (kept, *gone):
        one.parent.mkdir(parents=True, exist_ok=True)
        one.write_bytes(b"x")
    assert _sweep(staging, {kept.resolve()}) == len(gone)
    assert kept.exists() and not any(one.exists() for one in gone)
    assert sorted(p.name for p in staging.iterdir()) == ["01HSESSION"], "empty folders go too"
    assert _sweep(tmp_path / "never made", set()) == 0


@pytest.mark.unit
def test_a_staged_file_that_cannot_be_removed_is_passed_over_and_the_sweep_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "staging"
    held_open = staging / "01HSESSION" / "busy.part"
    other = staging / "01HSESSION" / "free.part"
    held_open.parent.mkdir(parents=True)
    for one in (held_open, other):
        one.write_bytes(b"x")
    unlink = Path.unlink

    def refuse_one(self: Path, missing_ok: bool = False) -> None:
        if self.name == held_open.name:
            raise PermissionError("in use")
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse_one)
    assert _sweep(staging, set()) == 1
    assert held_open.exists() and not other.exists()


@pytest.mark.unit
async def test_the_sweep_runs_with_the_restart_and_keeps_what_manifests_name(
    tmp_path: Path,
) -> None:
    staging = tmp_path / "staging"
    kept, gone = staging / "s" / "a.part", staging / "s" / "b.part"
    for one in (kept, gone):
        one.parent.mkdir(parents=True, exist_ok=True)
        one.write_bytes(b"x")

    class _Store:
        async def unfinished(self) -> list[str]:
            return []

        async def staged_paths(self) -> set[str]:
            return {str(kept)}

    sessions = SwapSessions.__new__(SwapSessions)
    sessions.store = _Store()  # type: ignore[assignment]
    sessions.staging = staging
    sessions._live = {}
    sessions._now = lambda: 0.0
    assert await sessions.settle_after_restart() == []
    assert kept.exists() and not gone.exists()
    assert await asyncio.wait_for(sessions.sweep_staging(), EVENTUALLY_SECONDS) == 0


@pytest.mark.unit
async def test_a_file_checked_or_failed_while_a_stream_waited_is_not_opened_again() -> None:
    """A late header for a file another stream just finished: nothing is staged for it again."""
    receiving = _Receiving.__new__(_Receiving)
    receiving._opening = {}
    receiving.incoming = {}
    receiving.verified = {0}
    receiving.failed_files = {1}
    for index in (0, 1):
        assert await receiving._incoming_for(index, 10, "v" * 64, True) is None
    assert receiving.incoming == {}


@pytest.mark.unit
async def test_a_file_asked_for_only_past_hidden_is_let_go_and_never_landed(
    tmp_path: Path,
) -> None:
    """It comes, its bytes check out, and it is done without a landing: the library keeps the one
    copy it had in Hidden, and the staged copy is removed."""
    staged = tmp_path / "k1.part"
    staged.write_bytes(b"x")
    dropped: list[str] = []

    async def land(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a file let go was landed")

    async def drop_manifest(_session: str, key: str) -> None:
        dropped.append(key)

    receiving = _Receiving.__new__(_Receiving)
    receiving.live = SimpleNamespace(  # type: ignore[assignment]
        short_id="s",
        id="s1",
        context=None,
        owner=SimpleNamespace(land=land, store=SimpleNamespace(drop_manifest=drop_manifest)),
    )
    receiving.offer = Offer(
        files=[
            OfferedFile.model_validate(
                {"key": "k1", "size": 1, "identity": "i", "kind": "video", "title": "Clip"}
            )
        ]
    )
    receiving.diff = Diff(wanted=["k1"], people={})
    receiving.landing_session = object()  # type: ignore[assignment]
    receiving.skipped = frozenset()
    receiving.let_go = frozenset({"k1"})
    receiving.done_files, receiving.failed_files = set(), set()
    receiving.landing = asyncio.Queue()
    receiving.landing.put_nowait((0, tmp_path, "", 0))
    receiving.landing.get_nowait()
    receiving.check_resolved = lambda: None  # type: ignore[method-assign]
    receiving.key_of = lambda index: "k1"  # type: ignore[method-assign]

    await receiving._land_one(asyncio.Semaphore(0), 0, staged, "d" * 64)

    assert receiving.done_files == {0} and receiving.failed_files == set()
    assert not staged.exists() and dropped == ["k1"]


@pytest.mark.unit
def test_start_offers_send_receive_or_exchange() -> None:
    """Send and Exchange offer something; Receive offers nothing and takes into a folder."""
    from sift.slices.swap.models import Chosen, StartSwap

    picked = [Chosen(kind="person", id="p")]
    assert StartSwap(chosen=picked, tunnel_id="t").takes is False
    assert StartSwap(chosen=picked, tunnel_id="t", two_way=True).takes is True
    assert StartSwap(tunnel_id="t", receive=True).takes is True
    for wrong in (
        {"tunnel_id": "t"},
        {"tunnel_id": "t", "receive": True, "chosen": picked},
        {"tunnel_id": "t", "receive": True, "two_way": True},
    ):
        with pytest.raises(ValidationError):
            StartSwap.model_validate(wrong)


@pytest.mark.unit
def test_history_says_each_sides_way_in_a_swap_that_only_receives() -> None:
    from sift.kernel.access.sentences_pieces import text_of
    from sift.kernel.access.sentences_swaps import swap_ended

    said = {
        only: text_of(swap_ended({"role": role, "reason": "done", "files": 2, "only": only}))
        for role, only in (("host", "receive"), ("guest", "send"))
    }
    assert "2 files received" in said["receive"] and "2 files sent" in said["send"]


class _Said:
    def __init__(self) -> None:
        self.said: list[dict[str, Any]] = []

    async def send(self, message: dict[str, Any]) -> None:
        self.said.append(message)


@pytest.mark.unit
async def test_a_stream_that_waited_its_turn_for_a_file_settled_meanwhile_opens_nothing() -> None:
    """A file checked, or failed, by another stream while this one waited to open it: this
    stream says which, and opens no map and stages nothing for it."""
    receiving = _Receiving.__new__(_Receiving)
    receiving.offer = Offer(files=[OfferedFile.model_validate({**_FILE, "key": k}) for k in "ab"])
    receiving.live = SimpleNamespace()  # type: ignore[assignment]
    receiving._opening = {}
    receiving.incoming = {}
    receiving.verified = {0}
    receiving.failed_files = {1}
    header = {"size": 1, "chunk_size": CHUNK_SIZE, "digest": "d" * 64}
    conn = _Said()
    for index in (0, 1):
        await receiving._receive_file(conn, index, header, lambda: None)  # type: ignore[arg-type]
    assert conn.said == [{"file_done": 0}, {"skip": 1}]
    assert receiving.incoming == {}
