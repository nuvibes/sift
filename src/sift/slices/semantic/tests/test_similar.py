# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.content import perceptual
from sift.slices.semantic import similar
from sift.slices.semantic.similar import SimilarFinder, Tier
from sift.testing.loop_free import answered_while

pytestmark = pytest.mark.unit


@dataclass(frozen=True)
class Fingerprint:
    asset_id: str
    identity: str = "digest"
    media_type: str = "video"
    phash: str | None = None
    videohash: str | None = None


class Reads:
    def __init__(self, *fingerprints: Fingerprint) -> None:
        self._fingerprints = list(fingerprints)

    async def fingerprints(self, *, within: object = None) -> list[Any]:
        return list(self._fingerprints)


def finder(*fingerprints: Fingerprint) -> SimilarFinder:
    return SimilarFinder(Reads(*fingerprints), None)  # type: ignore[arg-type]


async def test_the_nearest_fingerprints_come_back_closest_first() -> None:
    found = await finder(
        Fingerprint("mine", phash="0000000000000000"),
        Fingerprint("nearer", phash="0000000000000001"),
        Fingerprint("near", phash="0000000000000007"),
    ).perceptual("mine")

    assert found.tier is Tier.MATCHES
    assert [asset_id for asset_id, _ in found.neighbours] == ["nearer", "near"]


def _bits(count: int, width: int = 16) -> str:
    return f"{(1 << count) - 1:0{width}x}"


async def test_a_file_further_than_the_content_layers_edge_is_no_answer() -> None:
    edge = int(perceptual.NEAR_SHARE * 64)
    found = await finder(
        Fingerprint("mine", phash=_bits(0)),
        Fingerprint("at the edge", phash=_bits(edge)),
        Fingerprint("past it", phash=_bits(edge + 1)),
        Fingerprint("unrelated", phash="ffffffffffffffff"),
    ).perceptual("mine")

    assert [asset_id for asset_id, _ in found.neighbours] == ["at the edge"]


async def test_a_count_on_a_long_fingerprint_is_ranked_as_the_share_it_is() -> None:
    found = await finder(
        Fingerprint("mine", phash=_bits(0), videohash=_bits(0, 480)),
        Fingerprint("same video", phash=_bits(30), videohash=_bits(14, 480)),
        Fingerprint("a photograph", media_type="image", phash=_bits(9)),
    ).perceptual("mine")

    assert [asset_id for asset_id, _ in found.neighbours] == ["same video", "a photograph"]


async def test_a_file_is_never_its_own_lookalike() -> None:
    found = await finder(
        Fingerprint("mine", phash="0000000000000000"),
        Fingerprint("other", phash="0000000000000001"),
    ).perceptual("mine")

    assert [asset_id for asset_id, _ in found.neighbours] == ["other"]


async def test_a_file_with_no_fingerprint_of_its_own_finds_nothing() -> None:
    found = await finder(
        Fingerprint("mine", phash=None),
        Fingerprint("other", phash="0000000000000001"),
    ).perceptual("mine")

    assert found.neighbours == ()


async def test_a_file_the_library_has_never_heard_of_finds_nothing() -> None:
    found = await finder(Fingerprint("other", phash="0000")).perceptual("missing")

    assert found.neighbours == ()


async def test_a_file_whose_fingerprint_cannot_be_compared_is_skipped() -> None:
    found = await finder(
        Fingerprint("mine", phash="0000000000000000"),
        Fingerprint("odd", phash="00"),
        Fingerprint("fine", phash="0000000000000001"),
    ).perceptual("mine")

    assert [asset_id for asset_id, _ in found.neighbours] == ["fine"]


async def test_the_closest_kind_answers_where_both_files_have_several() -> None:
    found = await finder(
        Fingerprint("mine", phash="0123456789abcdef", videohash=_bits(0, 480)),
        Fingerprint("source", phash="0123456789abcdef", videohash=_bits(200, 480)),
    ).perceptual("mine")

    assert found.neighbours == (("source", 0.0),)


async def test_only_as_many_as_were_asked_for_come_back() -> None:
    many = [Fingerprint(f"a{index}", phash=f"{index:016x}") for index in range(20)]
    found = await finder(Fingerprint("mine", phash="0" * 16), *many).perceptual("mine", limit=3)

    assert len(found.neighbours) == 3


async def test_an_asker_is_ranked_nothing_when_their_files_cannot_be_read() -> None:
    lookalikes = finder(Fingerprint("mine", phash="0" * 16), Fingerprint("other", phash="0" * 16))

    assert (await lookalikes.perceptual("mine", asker=Viewer("u", Role.GUEST))).neighbours == ()
    assert (await lookalikes.perceptual("mine")).neighbours == (("other", 0.0),)


async def test_the_comparison_leaves_the_loop_free(monkeypatch: pytest.MonkeyPatch) -> None:

    def nothing_near(
        fingerprints: Any, asset_id: str, limit: int, among: Any
    ) -> tuple[tuple[str, float], ...]:
        return ()

    heard: list[bool] = []
    compared = answered_while(nothing_near, asyncio.get_running_loop(), heard)
    monkeypatch.setattr(similar, "_nearest", compared)

    found = await finder(Fingerprint("mine", phash="0000000000000000")).perceptual("mine")

    assert found.neighbours == ()
    assert heard == [True], "the loop was held by the comparison"
