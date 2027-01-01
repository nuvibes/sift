# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

import pytest

from sift.kernel.records import FoundRecord, Subject
from sift.slices.stash_boxes import adapter as adapter_module
from sift.slices.stash_boxes.adapter import (
    _BY_FINGERPRINT,
    EXACT,
    LONE,
    ONE_OF_SEVERAL,
    USERNAME_REFS,
    Box,
    SessionFactory,
    StashBoxAdapter,
    StashBoxRefused,
    StashBoxUnreachable,
    _picture,
    as_json,
    from_json,
    network_name,
    ranked,
)
from sift.slices.stash_boxes.reading import _site

A_BOX = Box(id="box-1", name="StashDB", endpoint="https://stashdb.example/graphql", api_key="k")


class _Answer:
    def __init__(self, body: Any, status: int = 200, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.headers = headers or {}
        self._raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.content = self

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        for at in range(0, len(self._raw), size):
            yield self._raw[at : at + size]

    async def __aenter__(self) -> _Answer:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Session:
    def __init__(self, answers: list[_Answer]) -> None:
        self._answers = answers
        self.sent: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> _Answer:
        self.sent.append({"url": url, **kwargs})
        return self._answers.pop(0)


def _factory(session: _Session) -> SessionFactory:

    @asynccontextmanager
    async def open_session(**_: Any) -> AsyncIterator[_Session]:
        yield session

    return cast("SessionFactory", open_session)


def _adapter(*answers: _Answer) -> tuple[StashBoxAdapter, _Session]:
    session = _Session(list(answers))
    return StashBoxAdapter(_factory(session), clock=lambda: 1000.0), session


async def test_a_200_carrying_errors_is_a_failure_and_not_an_empty_result() -> None:
    adapter, _ = _adapter(_Answer({"errors": [{"message": "not authorized"}], "data": None}))

    with pytest.raises(StashBoxUnreachable) as refused:
        await adapter.search(A_BOX, "anybody")

    assert "not authorized" in str(refused.value)


async def test_the_key_travels_in_the_apikey_header() -> None:
    adapter, session = _adapter(_Answer({"data": {"searchPerformers": {"performers": []}}}))

    await adapter.search(A_BOX, "anybody")

    assert session.sent[0]["headers"]["ApiKey"] == "k"


async def test_a_box_with_no_key_is_asked_without_one_rather_than_refused() -> None:
    adapter, session = _adapter(_Answer({"data": {"searchPerformers": {"performers": []}}}))

    await adapter.search(dataclasses.replace(A_BOX, api_key=None), "anybody")

    assert "ApiKey" not in session.sent[0]["headers"]


async def test_a_refusal_is_a_hard_stop_and_says_so() -> None:
    adapter, _ = _adapter(_Answer({}, status=429, headers={"Retry-After": "30"}))

    with pytest.raises(StashBoxRefused) as refused:
        await adapter.search(A_BOX, "anybody")

    assert "limiting requests" in str(refused.value)


async def test_an_empty_term_asks_nobody_anything() -> None:
    adapter, session = _adapter()

    assert await adapter.search(A_BOX, "   ") == []
    assert session.sent == []


async def test_a_performer_comes_back_in_sifts_words() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "searchPerformers": {
                        "performers": [
                            {
                                "id": "abc",
                                "name": "A Name",
                                "disambiguation": "the singer",
                                "aliases": ["Another"],
                                "country": "US",
                                "band_size": 32,
                                "cup_size": "B",
                                "waist_size": 24,
                                "hip_size": 34,
                                "scene_count": 12,
                                "urls": [
                                    {
                                        "url": "https://example.com/esmewrenfield",
                                        "site": {"name": "Site"},
                                    },
                                    {"url": "https://iafd.com/person/x", "site": {"name": "IAFD"}},
                                ],
                                "images": [
                                    {
                                        "id": "i",
                                        "url": "https://img/1",
                                        "width": 800,
                                        "height": 1200,
                                    }
                                ],
                            }
                        ]
                    }
                }
            }
        )
    )

    found = await adapter.search(A_BOX, "a name")

    assert len(found) == 1
    one = found[0]
    assert one.subject is Subject.PERSON
    assert one.name == "A Name"
    assert one.disambiguation == "the singer"
    assert one.file_count == 12
    assert one.fields["aliases"] == ["Another"]
    assert one.fields["measurements"] == "32-B-24-34"
    assert one.fields["accounts"] == [
        {"site": "", "handle": "esmewrenfield", "url": "https://example.com/esmewrenfield"}
    ]
    assert one.fields["links"] == ["https://iafd.com/person/x"]
    assert one.image_url == "https://img/1"


async def test_a_superseded_id_is_followed_rather_than_orphaned() -> None:
    adapter, session = _adapter(
        _Answer({"data": {"findPerformer": {"id": "old", "name": "Old", "merged_into_id": "new"}}}),
        _Answer({"data": {"findPerformer": {"id": "new", "name": "New"}}}),
    )

    found = await adapter.person(A_BOX, "old")

    assert found is not None
    assert found.name == "New"
    assert len(session.sent) == 2


async def test_a_degenerate_fingerprint_is_never_sent() -> None:
    adapter, session = _adapter()

    assert await adapter.recognise(A_BOX, {"phash": "0" * 16}) == []
    assert session.sent == []


async def test_a_perceptual_only_answer_with_a_pile_in_it_is_a_no() -> None:
    scenes = [{"id": str(n), "title": f"Scene {n}"} for n in range(20)]
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [scenes]}}))

    assert await adapter.recognise(A_BOX, {"phash": "a1b2c3d4e5f60718"}) == []


async def test_an_exact_hash_answer_is_kept_however_many_come_back() -> None:
    scenes: list[dict[str, object]] = [{"id": str(n), "title": f"Scene {n}"} for n in range(20)]
    scenes[7]["fingerprints"] = [
        {"hash": "1234567890ABCDEF", "algorithm": "OSHASH", "duration": 60}
    ]
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [scenes]}}))

    found = await adapter.recognise(A_BOX, {"oshash": "1234567890abcdef"})

    assert len(found) == 20
    assert found[0].remote_id == "7"
    assert found[0].confidence == EXACT


_OURS = {"oshash": "1234567890abcdef", "phash": "fdd5a1d5a0d5a1d5"}


def _answered(*scenes: dict[str, Any]) -> _Answer:
    return _Answer({"data": {"findScenesBySceneFingerprints": [list(scenes)]}})


async def test_a_scene_that_came_back_on_the_picture_alone_is_not_exact() -> None:
    adapter, _ = _adapter(
        _answered(
            {
                "id": "1",
                "title": "Some Other Film",
                "duration": 232,
                "fingerprints": [
                    {"hash": "fdd5a1d5a0d5a1d4", "algorithm": "PHASH", "duration": 232},
                    {"hash": "0000aaaa0000aaaa", "algorithm": "OSHASH", "duration": 232},
                ],
            }
        )
    )

    found = await adapter.recognise(A_BOX, _OURS)

    assert [one.confidence for one in found] == [LONE]


async def test_a_scene_carrying_the_files_md5_is_exact() -> None:
    adapter, _ = _adapter(
        _answered(
            {"id": "1", "fingerprints": [{"hash": "ab" * 16, "algorithm": "MD5", "duration": 9}]}
        )
    )

    found = await adapter.recognise(A_BOX, {"md5": "AB" * 16, "phash": _OURS["phash"]})

    assert [one.confidence for one in found] == [EXACT]


async def test_a_lone_scene_whose_picture_is_far_off_is_only_a_candidate() -> None:
    far = f"{int(_OURS['phash'], 16) ^ 0x1FF:016x}"
    adapter, _ = _adapter(
        _answered({"id": "1", "fingerprints": [{"hash": far, "algorithm": "PHASH", "duration": 9}]})
    )

    found = await adapter.recognise(A_BOX, _OURS)

    assert [one.confidence for one in found] == [ONE_OF_SEVERAL]


async def test_a_pile_is_a_no_when_the_exact_hash_sent_matched_none_of_it() -> None:
    scenes = [{"id": str(n), "title": f"Scene {n}"} for n in range(20)]
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [scenes]}}))

    assert await adapter.recognise(A_BOX, _OURS) == []


async def test_one_perceptual_answer_is_strong_but_not_certain() -> None:
    close = {"hash": "a1b2c3d4e5f60719", "algorithm": "PHASH", "duration": 60}
    adapter, _ = _adapter(_answered({"id": "1", "title": "One", "fingerprints": [close]}))

    found = await adapter.recognise(A_BOX, {"phash": "a1b2c3d4e5f60718"})

    assert [one.confidence for one in found] == [0.8]


def test_a_picture_reported_as_minus_one_wide_is_not_the_biggest_one() -> None:
    biggest = _picture(
        [
            {"url": "https://img/broken", "width": -4000, "height": -6000},
            {"url": "https://img/real", "width": 400, "height": 600},
        ]
    )

    assert biggest == "https://img/real"


def test_a_picture_with_no_size_is_ranked_after_every_sized_one_and_never_dropped() -> None:
    from sift.slices.stash_boxes.adapter import _pictures

    assert _pictures(
        [
            {"url": "https://img/vector", "width": -1, "height": -1},
            {"url": "https://img/small", "width": 40, "height": 20},
            {"url": "https://img/nosize"},
            {"url": "https://img/big", "width": 400, "height": 200},
        ]
    ) == ("https://img/big", "https://img/small", "https://img/vector", "https://img/nosize")
    assert _picture([{"url": "https://img/vector", "width": -1, "height": -1}]) == (
        "https://img/vector"
    )


def test_nothing_at_all_is_no_picture() -> None:
    assert _picture([]) is None
    assert _picture(None) is None
    assert _picture([{"width": 10, "height": 10}, "not a picture"]) is None


async def test_an_answer_survives_a_trip_through_the_cache() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "searchPerformers": {
                        "performers": [{"id": "abc", "name": "A Name", "aliases": ["X"]}]
                    }
                }
            }
        )
    )
    found = await adapter.search(A_BOX, "a name")

    back = from_json(as_json(found))

    assert [one.name for one in back] == ["A Name"]
    assert back[0].fields["aliases"] == ["X"]
    assert back[0].subject is Subject.PERSON
    assert back[0].confidence == found[0].confidence


async def test_something_that_is_not_an_answer_is_a_failure_not_a_crash() -> None:
    adapter, _ = _adapter(_Answer("a page of html"))

    with pytest.raises(StashBoxUnreachable):
        await adapter.search(A_BOX, "anybody")


class _Bytes(_Answer):
    PIECE = 3

    def __init__(
        self,
        body: bytes,
        kind: str = "image/jpeg",
        status: int = 200,
        piece: int | None = None,
    ) -> None:
        super().__init__(None, status, {"Content-Type": kind})
        self._bytes = body
        self._piece = piece or self.PIECE

    async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
        for at in range(0, len(self._bytes), self._piece):
            yield self._bytes[at : at + self._piece]


class _GetSession(_Session):
    def get(self, url: str, **kwargs: Any) -> _Answer:
        self.sent.append({"url": url, **kwargs})
        return self._answers.pop(0)


def _getter(*answers: _Answer) -> tuple[StashBoxAdapter, _GetSession]:
    session = _GetSession(list(answers))
    return StashBoxAdapter(_factory(session), clock=lambda: 1000.0), session


async def test_a_picture_on_another_host_is_never_fetched() -> None:
    adapter, session = _getter()

    assert await adapter.picture(A_BOX, "http://10.0.0.1/admin") is None
    assert session.sent == []


async def test_a_picture_that_is_not_an_image_is_refused() -> None:
    adapter, _ = _getter(_Bytes(b"<html>", kind="text/html"))

    assert await adapter.picture(A_BOX, "https://stashdb.example/img/1") is None


async def test_a_vector_is_refused_everywhere_but_a_cover_fetch() -> None:
    drawing = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    adapter, _ = _getter(_Bytes(drawing, kind="image/svg+xml"))

    assert await adapter.picture(A_BOX, "https://stashdb.example/img/1") is None

    adapter, _ = _getter(_Bytes(drawing, kind="image/svg+xml"))

    got = await adapter.picture(A_BOX, "https://stashdb.example/img/1", vector=True)

    assert got == (drawing, "image/svg+xml")


async def test_a_picture_over_the_cap_is_refused_rather_than_read() -> None:
    from sift.slices.stash_boxes.adapter import MAX_PICTURE_BYTES

    adapter, _ = _getter(_Bytes(b"x" * (MAX_PICTURE_BYTES + 1), piece=1024 * 1024))

    assert await adapter.picture(A_BOX, "https://stashdb.example/img/1") is None


async def test_a_picture_on_the_boxs_own_host_comes_back_with_its_type() -> None:
    whole = b"\xff\xd8\xff" + b"a picture is longer than one packet" * 40
    adapter, session = _getter(_Bytes(whole, kind="image/jpeg"))

    got = await adapter.picture(A_BOX, "https://stashdb.example/img/1")

    assert got == (whole, "image/jpeg")
    assert "ApiKey" not in str(session.sent[0].get("headers", {}))


async def test_a_picture_arrives_whole_rather_than_as_its_first_packet() -> None:
    whole = bytes(range(256)) * 500
    adapter, _ = _getter(_Bytes(whole))

    got = await adapter.picture(A_BOX, "https://stashdb.example/img/1")

    assert got is not None
    assert len(got[0]) == len(whole), "the picture came back truncated"


async def test_a_site_comes_back_as_a_site_in_sifts_words() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "searchStudio": [
                        {
                            "id": "s1",
                            "name": "A Studio",
                            "aliases": ["Elsewhere", 7],
                            "parent": {"id": "p1", "name": "A Network"},
                            "urls": [{"url": "https://example.test/s"}, {"nothing": "here"}],
                        }
                    ]
                }
            }
        )
    )

    found = await adapter.search_sites(A_BOX, "a studio")

    assert len(found) == 1
    one = found[0]
    assert one.subject is Subject.SITE
    assert one.name == "A Studio"
    assert one.fields["aliases"] == ["Elsewhere"], "an alias that is not text is not an alias"
    assert one.fields["parent"] == "A Network"
    assert one.fields["links"] == ["https://example.test/s"]


async def test_a_site_with_no_parent_carries_none_rather_than_an_empty_one() -> None:
    adapter, _ = _adapter(_Answer({"data": {"searchStudio": [{"id": "s1", "name": "A Studio"}]}}))

    found = await adapter.search_sites(A_BOX, "a studio")

    assert "parent" not in found[0].fields


async def test_a_tag_comes_back_with_its_one_category() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "searchTag": [
                        {
                            "id": "t1",
                            "name": "beach",
                            "description": "Sand.",
                            "aliases": ["seaside"],
                            "category": {"id": "c1", "name": "Location", "group": "SCENE"},
                        }
                    ]
                }
            }
        )
    )

    found = await adapter.search_tags(A_BOX, "beach")

    assert found[0].subject is Subject.TAG
    assert found[0].fields["category"] == "Location"
    assert "group" not in found[0].fields


async def test_a_name_that_is_only_spaces_asks_nobody_anything() -> None:
    adapter, session = _adapter()

    assert await adapter.search_sites(A_BOX, "   ") == []
    assert await adapter.search_tags(A_BOX, "  ") == []
    assert session.sent == []


async def test_one_site_and_one_tag_by_id_come_back_or_do_not() -> None:
    adapter, _ = _adapter(
        _Answer({"data": {"findStudio": {"id": "s1", "name": "A Studio"}}}),
        _Answer({"data": {"findStudio": None}}),
        _Answer({"data": {"findTag": {"id": "t1", "name": "beach"}}}),
        _Answer({"data": {"findTag": None}}),
    )

    assert (await adapter.site(A_BOX, "s1")) is not None
    assert (await adapter.site(A_BOX, "gone")) is None
    assert (await adapter.tag(A_BOX, "t1")) is not None
    assert (await adapter.tag(A_BOX, "gone")) is None


async def test_one_scene_by_id_is_asked_by_its_id_and_read_as_certain() -> None:
    adapter, session = _adapter(
        _Answer({"data": {"findScene": {"id": "s1", "title": "Tide pools"}}}),
        _Answer({"data": {"findScene": None}}),
    )

    found = await adapter.scene(A_BOX, "s1")

    assert found is not None
    assert (found.subject, found.remote_id, found.confidence) == (Subject.ASSET, "s1", 1.0)
    assert "findScene(id: $id)" in session.sent[0]["json"]["query"]
    assert session.sent[0]["json"]["variables"] == {"id": "s1"}
    assert await adapter.scene(A_BOX, "gone") is None


async def test_a_superseded_id_that_leads_nowhere_answers_with_nothing() -> None:
    adapter, _ = _adapter(
        _Answer({"data": {"findPerformer": {"id": "old", "name": "Old", "merged_into_id": "new"}}}),
        _Answer({"data": {"findPerformer": None}}),
    )

    assert await adapter.person(A_BOX, "old") is None


async def test_a_pointer_to_itself_is_not_followed() -> None:
    adapter, session = _adapter(
        _Answer(
            {"data": {"findPerformer": {"id": "same", "name": "A Name", "merged_into_id": "same"}}}
        )
    )

    found = await adapter.person(A_BOX, "same")

    assert found is not None and found.name == "A Name"
    assert len(session.sent) == 1


async def test_a_mark_reads_as_one_line_however_much_of_it_the_stash_box_carries() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "searchPerformers": {
                        "performers": [
                            {
                                "id": "p1",
                                "name": "A Name",
                                "tattoos": [
                                    {"location": "left arm", "description": "a rose"},
                                    {"location": "right arm"},
                                    {"description": "a star"},
                                    {},
                                    "not an entry at all",
                                ],
                            }
                        ]
                    }
                }
            }
        )
    )

    found = await adapter.search(A_BOX, "a name")

    assert found[0].fields["tattoos"] == ["left arm: a rose", "right arm", "a star"]


async def test_an_id_the_box_does_not_know_answers_with_nothing() -> None:
    adapter, _ = _adapter(_Answer({"data": {"findPerformer": None}}))

    assert await adapter.person(A_BOX, "nobody") is None


async def test_a_refusal_the_service_gives_is_reported_by_its_status() -> None:
    adapter, _ = _adapter(_Answer({"data": None}, status=500))

    with pytest.raises(StashBoxUnreachable) as refused:
        await adapter.search(A_BOX, "anybody")

    assert "500" in str(refused.value)


async def test_a_connection_that_fails_names_the_box_and_never_the_address() -> None:
    import aiohttp

    class _Broken(_Session):
        def post(self, url: str, **kwargs: Any) -> _Answer:
            raise aiohttp.ClientError("https://stashdb.example/graphql?apikey=the-real-key")

    session = _Broken([])
    adapter = StashBoxAdapter(_factory(session), clock=lambda: 1000.0)

    with pytest.raises(StashBoxUnreachable) as refused:
        await adapter.search(A_BOX, "anybody")

    assert str(refused.value) == "Sift couldn't connect to StashDB."
    assert "the-real-key" not in str(refused.value)


async def test_a_service_that_does_not_answer_in_time_says_so() -> None:
    class _Slow(_Session):
        def post(self, url: str, **kwargs: Any) -> _Answer:
            raise TimeoutError

    adapter = StashBoxAdapter(_factory(_Slow([])), clock=lambda: 1000.0)

    with pytest.raises(StashBoxUnreachable) as refused:
        await adapter.search(A_BOX, "anybody")

    assert "didn't respond in time." in str(refused.value)


async def test_an_address_with_nothing_after_the_host_carries_no_handle() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "searchPerformers": {
                        "performers": [
                            {
                                "id": "p1",
                                "name": "A Name",
                                "urls": [
                                    {"url": "https://example.test/", "site": {"name": "A Site"}},
                                    {"url": "https://example.test/1234", "site": {"name": "B"}},
                                    {
                                        "url": "https://example.test/index.html",
                                        "site": {"name": "C"},
                                    },
                                    {"url": "https://example.test/esmewrenfield"},
                                    {"url": "https://example.test/neve", "site": {"name": "D"}},
                                ],
                            }
                        ]
                    }
                }
            }
        )
    )

    found = await adapter.search(A_BOX, "a name")

    assert found[0].fields["accounts"] == [
        {"site": "", "handle": "esmewrenfield", "url": "https://example.test/esmewrenfield"},
        {"site": "", "handle": "neve", "url": "https://example.test/neve"},
    ]
    assert found[0].fields["links"] == [
        "https://example.test/",
        "https://example.test/1234",
        "https://example.test/index.html",
    ]


A_CREATOR_BOX = Box(
    id="box-2",
    name="PMVStash",
    endpoint="https://pmvstash.example/graphql",
    api_key="k",
    studios_are_people=True,
)


_A_SCENE = {
    "id": "s1",
    "title": "An Edit",
    "studio": {"id": "c1", "name": "quillmoss"},
    "performers": [{"as": "Someone Else", "performer": {"name": "Someone Else"}}],
}


async def test_a_recognised_file_files_the_studio_as_a_PERSON_on_such_a_box() -> None:
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [[_A_SCENE]]}}))

    found = await adapter.recognise(A_CREATOR_BOX, {"oshash": "abc123abc123abc1"})

    assert found[0].fields["people"] == ["quillmoss", "Someone Else"]
    assert found[0].fields["creator"] == "quillmoss"
    assert "site" not in found[0].fields


async def test_a_person_picked_on_such_a_box_is_fetched_from_its_STUDIOS() -> None:
    adapter, session = _adapter(
        _Answer({"data": {"findStudio": {"id": "c1", "name": "quillmoss", "aliases": ["nu"]}}})
    )

    found = await adapter.person(A_CREATOR_BOX, "c1")

    assert found is not None
    assert (found.subject, found.remote_id, found.name) == (Subject.PERSON, "c1", "quillmoss")
    assert "findStudio" in session.sent[0]["json"]["query"]
    assert "findPerformer" not in session.sent[0]["json"]["query"]


async def test_an_ordinary_box_still_fetches_a_person_from_its_PERFORMERS() -> None:
    adapter, session = _adapter(_Answer({"data": {"findPerformer": {"id": "p1", "name": "Jane"}}}))

    assert await adapter.person(A_BOX, "p1") is not None
    assert "findPerformer" in session.sent[0]["json"]["query"]


_THE_OLD_WORD = "platform"


def test_a_kept_record_in_a_word_this_build_does_not_write_is_unreadable() -> None:
    kept = json.dumps(
        [{"source_id": "b", "remote_id": "s1", "subject": _THE_OLD_WORD, "name": "A Site"}]
    )

    assert from_json(kept) == []
    assert [(one.subject, one.name) for one in from_json(kept.replace(_THE_OLD_WORD, "site"))] == [
        (Subject.SITE, "A Site")
    ]


async def test_an_ordinary_box_still_files_the_studio_as_a_SITE() -> None:
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [[_A_SCENE]]}}))

    found = await adapter.recognise(A_BOX, {"oshash": "abc123abc123abc1"})

    assert found[0].fields["site"] == "quillmoss"
    assert found[0].fields["people"] == ["Someone Else"]
    assert "creator" not in found[0].fields


async def test_a_person_is_looked_for_among_the_STUDIOS_on_such_a_box() -> None:
    adapter, session = _adapter(
        _Answer(
            {
                "data": {
                    "searchStudio": [
                        {
                            "id": "c1",
                            "name": "quillmoss",
                            "aliases": ["quillmoss_"],
                            "urls": [{"url": "https://example.test/quillmoss"}],
                        }
                    ]
                }
            }
        )
    )

    found = await adapter.search(A_CREATOR_BOX, "quillmoss")

    assert "searchStudio" in session.sent[0]["json"]["query"], "the studios half must be asked"
    assert len(found) == 1
    one = found[0]
    assert one.subject is Subject.PERSON
    assert one.name == "quillmoss"
    assert one.fields["aliases"] == ["quillmoss_"]
    assert one.fields["links"] == ["https://example.test/quillmoss"]


async def test_the_network_a_creator_posts_under_never_lands_on_their_RECORD() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "searchStudio": [
                        {
                            "id": "c1",
                            "name": "quillmoss",
                            "parent": {"id": "n1", "name": "A Network"},
                        }
                    ]
                }
            }
        )
    )

    found = await adapter.search(A_CREATOR_BOX, "quillmoss")

    assert found[0].disambiguation == "A Network"
    assert "parent" not in found[0].fields


async def test_such_a_box_offers_no_SITES_at_all() -> None:
    adapter, session = _adapter()

    assert await adapter.search_sites(A_CREATOR_BOX, "quillmoss") == []
    assert session.sent == [], "nothing should have been asked at all"


async def test_an_ordinary_box_still_asks_the_PERFORMERS() -> None:
    adapter, session = _adapter(
        _Answer({"data": {"searchPerformers": {"performers": [{"id": "p1", "name": "Somebody"}]}}})
    )

    found = await adapter.search(A_BOX, "somebody")

    assert "searchPerformers" in session.sent[0]["json"]["query"]
    assert [one.name for one in found] == ["Somebody"]


def test_a_term_with_no_words_in_it_ranks_nothing_and_marks_nothing() -> None:
    found = [
        FoundRecord(source_id="box", remote_id="1", subject=Subject.PERSON, name="Jane"),
        FoundRecord(source_id="box", remote_id="2", subject=Subject.PERSON, name="Doe"),
    ]

    assert ranked(found, "   ") is found
    assert ranked(found, "") is found


def test_the_entries_answering_every_word_typed_lead_the_chooser() -> None:
    found = [
        FoundRecord(source_id="box", remote_id="1", subject=Subject.PERSON, name="Jane Someone"),
        FoundRecord(source_id="box", remote_id="2", subject=Subject.PERSON, name="Jane Doe"),
    ]

    marked = ranked(found, "jane doe")

    assert [one.remote_id for one in marked] == ["2", "1"]
    assert [one.every_word for one in marked] == [True, False]


def test_a_name_matched_only_in_part_is_kept_and_marked() -> None:
    found = [FoundRecord(source_id="box", remote_id="1", subject=Subject.PERSON, name="Jane")]

    marked = ranked(found, "jane doe")

    assert [one.remote_id for one in marked] == ["1"]
    assert marked[0].every_word is False


def test_a_word_is_matched_against_every_name_an_entry_goes_by() -> None:
    found = [
        FoundRecord(
            source_id="box",
            remote_id="1",
            subject=Subject.PERSON,
            name="Jane Doe",
            disambiguation="Northlight",
            fields={"aliases": ["Janie Northlight"]},
        )
    ]

    assert ranked(found, "janie northlight")[0].every_word is True


def test_the_services_own_order_is_kept_within_each_half() -> None:
    found = [
        FoundRecord(source_id="box", remote_id=str(n), subject=Subject.PERSON, name=name)
        for n, name in enumerate(["Jane Doe", "Jane Someone", "Jane Doe Two", "Jane Else"])
    ]

    assert [one.remote_id for one in ranked(found, "jane doe")] == ["0", "2", "1", "3"]


def test_the_scene_query_asks_for_every_field_the_record_reads() -> None:
    for asked in ("title", "details", "release_date", "production_date", "code", "duration"):
        assert asked in _BY_FINGERPRINT, asked
    assert "tags { name }" in _BY_FINGERPRINT
    assert "studio { id name aliases parent { id name } urls { url } }" in _BY_FINGERPRINT
    assert "performers { as performer { id name } }" in _BY_FINGERPRINT
    assert "fingerprints { hash algorithm duration }" in _BY_FINGERPRINT
    assert "urls { url" in _BY_FINGERPRINT


def test_a_kept_answer_that_is_not_a_list_of_records_reads_as_nothing() -> None:
    assert from_json('{"not": "a list"}') == []
    assert from_json('"a bare string"') == []
    assert from_json("null") == []
    assert from_json("[]") == []


def _routed(route: str | None, opened: list[str | None], *, up: bool = True) -> Any:

    @asynccontextmanager
    async def through(asked: str | None) -> AsyncIterator[str | None]:
        opened.append(asked)
        if asked is None:
            yield None
            return
        if not up:
            raise RuntimeError("The tunnel is not available, so nothing was sent.")
        yield "http://127.0.0.1:61080"

    return through


async def _ask_through(route: str | None, *, up: bool = True) -> tuple[_Session, list[str | None]]:
    session = _Session([_Answer({"errors": [{"message": "stop here"}]})])
    opened: list[str | None] = []
    adapter = StashBoxAdapter(
        _factory(session), through=_routed(route, opened, up=up), clock=lambda: 1000.0
    )
    with pytest.raises(StashBoxUnreachable):
        await adapter.search(dataclasses.replace(A_BOX, route=route), "anybody")
    return session, opened


async def test_a_tunnel_id_is_resolved_to_its_proxy_address_and_never_sent_as_one() -> None:
    session, opened = await _ask_through("01TUNNELID")

    assert opened == ["01TUNNELID"]
    assert session.sent[0]["proxy"] == "http://127.0.0.1:61080"


async def test_a_stored_proxy_address_is_used_as_it_stands() -> None:
    session, opened = await _ask_through("http://127.0.0.1:3128")

    assert opened == []
    assert session.sent[0]["proxy"] == "http://127.0.0.1:3128"


async def test_a_direct_box_goes_out_with_no_proxy() -> None:
    session, _ = await _ask_through(None)

    assert session.sent[0]["proxy"] is None


async def test_a_tunnel_that_is_down_refuses_in_the_boxes_words_and_sends_nothing() -> None:
    session = _Session([])
    adapter = StashBoxAdapter(
        _factory(session), through=_routed("01T", [], up=False), clock=lambda: 1000.0
    )

    with pytest.raises(
        StashBoxUnreachable,
        match=r"isn't connected or was deleted\. Turn it on in Settings > Sites and Tunnels, or select another one in Settings > Stash-boxes\.",
    ):
        await adapter.search(dataclasses.replace(A_BOX, route="01T"), "anybody")
    assert session.sent == []


async def test_a_box_on_a_private_address_gets_the_whole_guard_and_only_its_proxy() -> None:
    asked: list[dict[str, Any]] = []
    session = _Session([_Answer({"errors": [{"message": "stop here"}]})])

    @asynccontextmanager
    async def open_session(**kwargs: Any) -> AsyncIterator[_Session]:
        asked.append(kwargs)
        yield session

    adapter = StashBoxAdapter(cast("SessionFactory", open_session), clock=lambda: 1000.0)
    lan_box = dataclasses.replace(A_BOX, endpoint="http://192.168.1.20:9999/graphql")
    with pytest.raises(StashBoxUnreachable):
        await adapter.search(lan_box, "anybody")

    assert asked == [{"proxy": None}]


def _a_person_listing(*urls: tuple[str, str]) -> _Answer:
    return _Answer(
        {
            "data": {
                "searchPerformers": {
                    "performers": [
                        {
                            "id": "p1",
                            "name": "Esme Wrenfield",
                            "urls": [{"url": url, "site": {"name": word}} for url, word in urls],
                        }
                    ]
                }
            }
        }
    )


async def test_an_address_is_filed_under_its_hosts_site_never_under_the_boxs_word() -> None:
    adapter, _ = _adapter(
        _a_person_listing(
            ("https://www.reddit.com/user/esmewren", "Reddit User"),
            ("https://www.kink.com/model/esmewren", "Studio Profile"),
        )
    )

    found = await adapter.search(A_BOX, "esme")

    assert found[0].fields["accounts"] == [
        {"site": "Reddit", "handle": "esmewren", "url": "https://www.reddit.com/user/esmewren"},
        {"site": "Kink", "handle": "esmewren", "url": "https://www.kink.com/model/esmewren"},
    ]
    assert "links" not in found[0].fields


async def test_a_site_the_box_spells_another_way_takes_the_name_sift_gives_it() -> None:
    adapter, _ = _adapter(_a_person_listing(("https://justfor.fans/esmewren", "JustForFans")))

    found = await adapter.search(A_BOX, "esme")

    assert found[0].fields["accounts"] == [
        {"site": "JustFor.Fans", "handle": "esmewren", "url": "https://justfor.fans/esmewren"}
    ]


async def test_a_page_on_a_known_sites_subdomain_is_that_site() -> None:
    adapter, _ = _adapter(
        _a_person_listing(("https://old.reddit.com/user/esmewren", "Reddit User"))
    )

    found = await adapter.search(A_BOX, "esme")

    assert found[0].fields["accounts"] == [
        {"site": "Reddit", "handle": "esmewren", "url": "https://old.reddit.com/user/esmewren"}
    ]


async def test_a_host_the_pack_does_not_know_carries_no_site_and_never_the_boxs_word() -> None:
    adapter, _ = _adapter(
        _a_person_listing(
            ("https://esmewren.example.test/about/esmewren", "Home"),
            ("https://agency.example.test/talent/esmewren", "Modeling Agency"),
        )
    )

    found = await adapter.search(A_BOX, "esme")

    assert found[0].fields["accounts"] == [
        {"site": "", "handle": "esmewren", "url": "https://esmewren.example.test/about/esmewren"},
        {"site": "", "handle": "esmewren", "url": "https://agency.example.test/talent/esmewren"},
    ]


async def test_a_reference_database_is_still_a_link_whatever_the_box_calls_it() -> None:
    adapter, _ = _adapter(_a_person_listing(("https://www.iafd.com/person/esmewren", "Home")))

    found = await adapter.search(A_BOX, "esme")

    assert "accounts" not in found[0].fields
    assert found[0].fields["links"] == ["https://www.iafd.com/person/esmewren"]


async def test_a_stash_boxs_own_page_is_a_link_never_a_username() -> None:
    pages = (
        "https://theporndb.net/performers/esme-wrenfield",
        "https://stashdb.org/performers/esmewren",
        "https://fansdb.cc/performers/esmewren",
        "https://fansdb.xyz/performers/esmewren",
    )
    adapter, _ = _adapter(_a_person_listing(*((page, "Home") for page in pages)))

    found = await adapter.search(A_BOX, "esme")

    assert "accounts" not in found[0].fields
    assert found[0].fields["links"] == list(pages)


def _a_listing_of_sites(*urls: tuple[str, dict[str, Any]]) -> _Answer:
    performer = {
        "id": "p1",
        "name": "Esme Wrenfield",
        "urls": [{"url": u, "site": s} for u, s in urls],
    }
    return _Answer({"data": {"searchPerformers": {"performers": [performer]}}})


@pytest.mark.parametrize("category", ["Third-party databases", "Databases", "Other stash-boxes"])
async def test_a_site_the_box_files_as_a_database_is_a_link_whatever_its_host(
    category: str,
) -> None:
    page = "https://refs.example.test/people/esmewren"
    site = {"name": "Refbook", "url": "https://refs.example.test/", "category": {"name": category}}
    adapter, session = _adapter(_a_listing_of_sites((page, site)))

    found = await adapter.search(A_BOX, "esme")

    assert "accounts" not in found[0].fields
    assert found[0].fields["links"] == [page]
    assert "urls { url site { id name url category { name } } }" in session.sent[0]["json"]["query"]


async def test_a_site_the_box_files_as_social_media_stays_a_username() -> None:
    page = "https://posts.example.test/esmewren"
    site = {
        "name": "Postly",
        "url": "https://posts.example.test/",
        "category": {"name": "Social media"},
    }
    adapter, _ = _adapter(_a_listing_of_sites((page, site)))

    found = await adapter.search(A_BOX, "esme")

    assert found[0].fields["accounts"] == [{"site": "", "handle": "esmewren", "url": page}]


async def test_a_persons_own_home_page_with_no_name_in_it_is_a_link() -> None:
    adapter, _ = _adapter(_a_person_listing(("https://esmewren.example.test/", "Home")))

    found = await adapter.search(A_BOX, "esme")

    assert "accounts" not in found[0].fields
    assert found[0].fields["links"] == ["https://esmewren.example.test/"]


async def test_a_page_tab_a_channel_id_and_the_film_database_are_not_usernames() -> None:
    adapter, _ = _adapter(
        _a_person_listing(
            ("https://www.manyvids.com/Profile/1001/esmewren/Store/Videos", "ManyVids"),
            ("https://www.youtube.com/channel/UCesmewrenfield00000000A", "YouTube"),
            ("https://www.themoviedb.org/person/1000017-esme-wrenfield", "Home"),
        )
    )

    found = await adapter.search(A_BOX, "esme")

    accounts = found[0].fields["accounts"]
    assert isinstance(accounts, list)
    assert [entry["handle"] for entry in accounts] == ["esmewren"]
    assert found[0].fields["links"] == [
        "https://www.youtube.com/channel/UCesmewrenfield00000000A",
        "https://www.themoviedb.org/person/1000017-esme-wrenfield",
    ]


async def test_a_recognised_scene_keeps_the_boxs_own_id_for_each_person_and_its_site() -> None:
    scene = {
        "id": "s1",
        "title": "A Clip",
        "studio": {"id": "st-1", "name": "Northlight Media"},
        "performers": [
            {"as": "Jane Somebody", "performer": {"id": "pf-1", "name": "Jane Doe"}},
            {"performer": {"id": "pf-2", "name": "Esme Wrenfield"}},
            {"performer": {"name": "someone with no id"}},
        ],
    }
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [[scene]]}}))

    (found,) = await adapter.recognise(A_BOX, {"oshash": "abc123abc123abc1"})

    assert found.refs == {
        "person": {"Jane Somebody": "pf-1", "Esme Wrenfield": "pf-2"},
        "site": {"Northlight Media": "st-1"},
    }
    assert found.id_for("person", " jane somebody ") == "pf-1"
    assert found.id_for("person", "someone with no id") is None
    (kept,) = from_json(as_json([found]))
    assert kept.refs == found.refs


async def test_on_a_creators_box_the_studios_id_is_the_CREATORS() -> None:
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [[_A_SCENE]]}}))

    (found,) = await adapter.recognise(A_CREATOR_BOX, {"oshash": "abc123abc123abc1"})

    assert found.refs == {"person": {"quillmoss": "c1"}}


def test_a_kept_record_with_no_ids_or_ids_of_a_strange_shape_still_reads() -> None:
    plain = json.dumps(
        [{"source_id": "b", "remote_id": "r", "subject": "asset", "name": "A Clip", "fields": {}}]
    )
    strange = plain.replace('"fields": {}', '"fields": {}, "refs": {"person": ["not", "a map"]}')

    assert [one.refs for one in from_json(plain)] == [{}]
    assert [one.refs for one in from_json(strange)] == [{}]


async def test_a_box_set_to_a_tunnel_where_no_tunnels_exist_refuses_and_sends_nothing() -> None:
    session = _Session([])
    adapter = StashBoxAdapter(_factory(session), clock=lambda: 1000.0)

    with pytest.raises(
        StashBoxUnreachable,
        match=r"isn't connected or was deleted\. Turn it on in Settings > Sites and Tunnels, or select another one in Settings > Stash-boxes\.",
    ):
        await adapter.search(dataclasses.replace(A_BOX, route="01TUNNELID"), "anybody")
    assert session.sent == []


async def test_a_person_the_creators_box_has_no_studio_for_answers_with_nothing() -> None:
    adapter, _ = _adapter(_Answer({"data": {"findStudio": None}}))

    assert await adapter.person(A_CREATOR_BOX, "c-gone") is None


async def test_a_credit_that_is_not_a_record_is_passed_over_and_the_rest_kept() -> None:
    scene = {
        "id": "s1",
        "title": "A Clip",
        "performers": ["not a credit", {"performer": {"id": "pf-1", "name": "Jane Doe"}}],
    }
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [[scene]]}}))

    (found,) = await adapter.recognise(A_BOX, {"oshash": "abc123abc123abc1"})

    assert found.fields["people"] == ["Jane Doe"]
    assert found.refs == {"person": {"Jane Doe": "pf-1"}}


def test_a_kept_kind_whose_ids_are_all_empty_is_left_out_and_the_others_kept() -> None:
    kept = json.dumps(
        [
            {
                "source_id": "b",
                "remote_id": "r",
                "subject": "asset",
                "name": "A Clip",
                "fields": {},
                "refs": {"person": {"Jane Doe": "pf-1"}, "site": {"Northlight Media": ""}},
            }
        ]
    )

    assert [one.refs for one in from_json(kept)] == [{"person": {"Jane Doe": "pf-1"}}]


A_FAN_BOX = Box(id="box-3", name="FansDB", endpoint="https://fans.example/graphql", api_key="k")


def _creator_scene(studio: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "s9",
        "title": "A Clip",
        "studio": studio,
        "performers": [{"as": None, "performer": {"id": "p9", "name": "Esme Wrenfield"}}],
    }


async def test_a_creator_studio_under_a_network_is_a_username_on_the_networks_site() -> None:
    studio = {
        "id": "c9",
        "name": "quillmoss (OnlyFans)",
        "parent": {"id": "n1", "name": "OnlyFans (network)"},
        "urls": [{"url": "https://onlyfans.com/quillmoss"}],
    }
    adapter, session = _adapter(
        _Answer({"data": {"findScenesBySceneFingerprints": [[_creator_scene(studio)]]}})
    )

    found = await adapter.recognise(A_FAN_BOX, {"oshash": "abc123abc123abc1"})

    assert "parent { id name }" in session.sent[0]["json"]["query"]
    assert "site" not in found[0].fields
    assert found[0].fields["accounts"] == [
        {"site": "OnlyFans", "handle": "quillmoss", "url": "https://onlyfans.com/quillmoss"}
    ]
    assert found[0].fields["people"] == ["Esme Wrenfield"]
    assert found[0].refs["username"] == {"quillmoss": "c9"}
    assert "site" not in found[0].refs


async def test_a_creator_with_no_page_lands_on_the_site_the_pack_names_the_network() -> None:
    adapter, _ = _adapter(
        _Answer(
            {
                "data": {
                    "findScenesBySceneFingerprints": [
                        [
                            _creator_scene(
                                {
                                    "id": "c9",
                                    "name": "quillmoss (OnlyFans)",
                                    "parent": {"id": "n1", "name": "OnlyFans (network)"},
                                }
                            )
                        ]
                    ]
                }
            }
        )
    )

    found = await adapter.recognise(A_FAN_BOX, {"oshash": "abc123abc123abc1"})

    assert found[0].fields["accounts"] == [{"site": "OnlyFans", "handle": "quillmoss", "url": ""}]


@pytest.mark.parametrize(
    ("studio", "site"),
    [
        (
            {"id": "c1", "name": "Marrowvale Studios", "parent": {"id": "n", "name": "Marrowvale"}},
            "Marrowvale Studios",
        ),
        (
            {
                "id": "c1",
                "name": "Marrowvale Studio (Official)",
                "parent": {"id": "n", "name": "OnlyFans (network)"},
            },
            "Marrowvale Studio (Official)",
        ),
        (
            {"id": "c1", "name": "quillmoss (Quillhouse)", "parent": {"name": "Quillhouse"}},
            "quillmoss (Quillhouse)",
        ),
        ({"id": "c1", "name": "quillmoss (OnlyFans)"}, "quillmoss (OnlyFans)"),
    ],
)
async def test_a_studio_that_is_not_a_creator_stays_a_site(
    studio: dict[str, Any], site: str
) -> None:
    adapter, _ = _adapter(
        _Answer({"data": {"findScenesBySceneFingerprints": [[_creator_scene(studio)]]}})
    )

    found = await adapter.recognise(A_FAN_BOX, {"oshash": "abc123abc123abc1"})

    assert found[0].fields["site"] == site
    assert "accounts" not in found[0].fields
    assert found[0].refs["site"] == {site: "c1"}


async def test_a_box_whose_studios_are_people_never_reads_one_as_a_username() -> None:
    studio = {
        "id": "c9",
        "name": "quillmoss (OnlyFans)",
        "parent": {"id": "n1", "name": "OnlyFans (network)"},
        "urls": [{"url": "https://onlyfans.com/quillmoss"}],
    }
    adapter, _ = _adapter(
        _Answer({"data": {"findScenesBySceneFingerprints": [[_creator_scene(studio)]]}})
    )

    found = await adapter.recognise(A_CREATOR_BOX, {"oshash": "abc123abc123abc1"})

    assert found[0].fields["creator"] == "quillmoss (OnlyFans)"
    assert "accounts" not in found[0].fields


def test_a_network_is_called_by_its_own_name_and_never_the_boxs_bracket() -> None:
    assert network_name("Harbour Network") == "Harbour Network"
    assert network_name("Quillhouse (Network)") == "Quillhouse"
    assert network_name("Quillhouse (network) ") == "Quillhouse"
    assert network_name("(Network)") == "(Network)"


@pytest.mark.parametrize(
    "raw",
    [
        {"id": "n1", "name": "Quillhouse (Network)"},
        {"id": "n1", "name": "Quillhouse (network)", "parent": None},
        {"id": "s2", "name": "Quillhouse", "parent": {"id": "n1", "name": "Quillhouse (Network)"}},
        {"id": "s3", "name": "Northlight", "parent": {"id": "n1", "name": "Quillhouse (network)"}},
    ],
)
def test_no_site_a_box_names_carries_the_network_bracket_in_its_name(raw: dict[str, Any]) -> None:
    found = _site(A_BOX, raw, confidence=1.0)

    for said in (found.fields.get("name"), found.fields.get("parent")):
        assert said is None or "network" not in str(said).casefold()


def test_a_studios_parent_carries_its_own_name_and_the_boxs_id_under_both_spellings() -> None:
    studio = _site(
        A_BOX,
        {
            "id": "s1",
            "name": "Northlight Media",
            "parent": {"id": "n1", "name": "Quillhouse (Network)"},
        },
        confidence=1.0,
    )
    assert studio.fields["parent"] == "Quillhouse"
    assert studio.id_for("site", "Quillhouse") == "n1"
    assert studio.id_for("site", "Quillhouse (Network)") == "n1"

    network = _site(A_BOX, {"id": "n1", "name": "Quillhouse (Network)"}, confidence=1.0)
    assert network.fields["name"] == "Quillhouse"
    assert network.fields["aliases"] == ["Quillhouse (Network)"]
    assert network.name == "Quillhouse (Network)", "the chooser shows the box's own spelling"

    flagship = _site(
        A_BOX,
        {"id": "s2", "name": "Quillhouse", "parent": {"id": "n1", "name": "Quillhouse (Network)"}},
        confidence=1.0,
    )
    assert "parent" not in flagship.fields
    assert flagship.refs == {}


def _a_creators_scene(*performers: str) -> dict[str, Any]:
    return {
        "id": "s9",
        "title": "A Clip",
        "studio": {
            "id": "st-9",
            "name": "Esme Wrenfield",
            "aliases": ["esmewrenfield clips"],
            "urls": [
                {"url": "https://x.com/esmewrenfield"},
                {"url": "https://www.manyvids.com/Profile/1001/Esme-Wrenfield/Store/Videos/"},
            ],
        },
        "performers": [
            {"performer": {"id": f"pf-{at}", "name": one}} for at, one in enumerate(performers)
        ],
    }


async def test_a_creators_own_store_crediting_her_is_her_username_and_never_a_site() -> None:
    scene = _a_creators_scene("Esme Wrenfield")
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [[scene]]}}))

    (found,) = await adapter.recognise(A_BOX, {"oshash": "abc123abc123abc1"})

    assert "site" not in found.fields
    assert found.fields["accounts"] == [
        {
            "site": "ManyVids",
            "handle": "Esme-Wrenfield",
            "url": "https://www.manyvids.com/Profile/1001/Esme-Wrenfield/Store/Videos/",
        }
    ]
    assert found.refs[USERNAME_REFS] == {"Esme-Wrenfield": "st-9"}


async def test_a_scene_of_her_studio_that_does_not_credit_her_stays_a_site_for_now() -> None:
    scene = _a_creators_scene("Wren Halloway")
    adapter, _ = _adapter(_Answer({"data": {"findScenesBySceneFingerprints": [[scene]]}}))

    (found,) = await adapter.recognise(A_BOX, {"oshash": "abc123abc123abc1"})

    assert found.fields["site"] == "Esme Wrenfield"
    assert "accounts" not in found.fields


def test_a_creators_first_page_on_a_host_sift_knows_names_the_site() -> None:
    from sift.slices.stash_boxes.adapter import creator_account

    found = creator_account(
        {
            "name": "quillmoss (OnlyFans)",
            "parent": {"name": "OnlyFans (network)"},
            "urls": [
                "not a mapping",
                {"url": "https://example.invalid/quillmoss"},
                {"url": ""},
                {"url": "https://onlyfans.com/quillmoss"},
            ],
        }
    )
    assert found is not None
    assert (found.site, found.url) == ("OnlyFans", "https://onlyfans.com/quillmoss")


def test_a_scenes_evidence_reads_only_the_fingerprints_it_can_compare() -> None:
    from sift.slices.stash_boxes.adapter import _evidence

    scene = {
        "fingerprints": [
            "not a mapping",
            {"algorithm": "OSHASH", "hash": ""},
            {"algorithm": "PHASH", "hash": "ffffffffffffffff"},
            {"algorithm": "OSHASH", "hash": "ABC123ABC123ABC1"},
        ]
    }
    assert _evidence(scene, {"OSHASH": "abc123abc123abc1"}) == (True, None)
    assert _evidence({"fingerprints": None}, {"PHASH": "ffffffffffffffff"}) == (False, None)
    nearest = {
        "fingerprints": [
            {"algorithm": "PHASH", "hash": "fffffffffffffff0"},
            {"algorithm": "PHASH", "hash": "ff00ffffffffffff"},
            {"algorithm": "PHASH", "hash": "not-a-hash"},
        ]
    }
    assert _evidence(nearest, {"PHASH": "ffffffffffffffff"}) == (False, 4)


async def test_an_answer_past_the_cap_is_refused_and_not_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(adapter_module, "MAX_ANSWER_BYTES", 64)
    adapter, _ = _adapter(_Answer({"data": {"searchPerformers": {"performers": ["x" * 100]}}}))
    with pytest.raises(StashBoxUnreachable, match=r"'s response was too large\."):
        await adapter.search(A_BOX, "Neve")


async def test_an_answer_that_is_not_json_is_said_to_be_no_answer() -> None:
    adapter, _ = _adapter(_Answer(b"<html>"))
    with pytest.raises(StashBoxUnreachable, match=r"sent a response Sift doesn't understand\."):
        await adapter.search(A_BOX, "Neve")
