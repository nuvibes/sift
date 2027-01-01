# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

import pytest

from sift.kernel.enrichment import Missing
from sift.kernel.ledger import Actor
from sift.kernel.records import FoundRecord, Subject
from sift.slices.stash_boxes.enrich import (
    IMPORTED,
    AssetWriter,
    Invented,
    ToLink,
    linkable,
    record_who_invented,
)

pytestmark = pytest.mark.anyio


class _Asset:
    def __init__(
        self,
        title: str | None = None,
        release_date: str | None = None,
        details: str | None = None,
        production_date: str | None = None,
        site_code: str | None = None,
        music: str | None = None,
    ) -> None:
        self.title = title
        self.release_date = release_date
        self.details = details
        self.production_date = production_date
        self.site_code = site_code
        self.music = music


class _Content:
    def __init__(self, asset: _Asset | None = None) -> None:
        self.asset = asset
        self.links: list[str] = []

    async def get(self, asset_id: str) -> _Asset | None:
        _ = asset_id
        return self.asset

    def _set(self, key: str, value: str | None) -> None:
        if self.asset is None:
            self.asset = _Asset()
        setattr(self.asset, key, value)

    async def set_title(self, asset_id: str, title: str | None) -> None:
        _ = asset_id
        self._set("title", title)

    async def set_release_date(self, asset_id: str, date: str | None) -> None:
        _ = asset_id
        self._set("release_date", date)

    async def set_details(self, asset_id: str, details: str | None) -> None:
        _ = asset_id
        self._set("details", details)

    async def set_production_date(self, asset_id: str, date: str | None) -> None:
        _ = asset_id
        self._set("production_date", date)

    async def set_site_code(self, asset_id: str, code: str | None) -> None:
        _ = asset_id
        self._set("site_code", code)

    async def set_music(self, asset_id: str, music: str | None) -> None:
        _ = asset_id
        self._set("music", music)

    async def set_links(self, asset_id: str, urls: Sequence[str]) -> None:
        _ = asset_id
        self.links = list(urls)

    async def links_of(self, asset_id: str) -> list[str]:
        _ = asset_id
        return list(self.links)


class _Filing:
    def __init__(
        self,
        people: tuple[str, ...] = (),
        tags: tuple[str, ...] = (),
        site: str | None = None,
    ) -> None:
        self._people = people
        self._tags = tags
        self._site = site
        self.attributed: list[tuple[str, str]] = []
        self.tagged: list[tuple[str, str]] = []
        self.filed: list[tuple[str, str]] = []
        self.usernames: list[tuple[str, str, str, str, str | None]] = []
        self.boxes: list[str | None] = []

    async def people_on(self, asset_id: str) -> tuple[str, ...]:
        _ = asset_id
        return self._people

    async def tags_on(self, asset_id: str) -> tuple[str, ...]:
        _ = asset_id
        return self._tags

    async def site_of(self, asset_id: str) -> str | None:
        _ = asset_id
        return self._site

    async def attribute(
        self, asset_id: str, person_id: str, *, source: str, box_id: str | None = None
    ) -> None:
        _ = asset_id
        self.attributed.append((person_id, source))
        self.boxes.append(box_id)

    async def attach_tag(
        self, asset_id: str, tag_id: str, *, source: str, box_id: str | None = None
    ) -> None:
        _ = asset_id
        self.tagged.append((tag_id, source))
        self.boxes.append(box_id)

    async def file_under_site(
        self, asset_id: str, site: str, *, source: str, box_id: str | None = None
    ) -> None:
        _ = asset_id
        self.filed.append((site, source))
        self.boxes.append(box_id)
        self._site = site

    async def accounts_on(self, asset_id: str) -> tuple[dict[str, str], ...]:
        _ = asset_id
        return tuple(
            {"site": site, "handle": handle, "url": url}
            for site, handle, url, _source, _person in self.usernames
        )

    async def file_under_username(
        self,
        asset_id: str,
        *,
        site: str,
        handle: str,
        url: str | None,
        source: str,
        person_id: str | None = None,
        box_id: str | None = None,
    ) -> bool:
        _ = asset_id
        self.boxes.append(box_id)
        if any((site, handle) == (one[0], one[1]) for one in self.usernames):
            return False
        self.usernames.append((site, handle, url or "", source, person_id))
        return True


class _Naming:
    def __init__(self, known: set[str] | None = None) -> None:
        self.known = known or set()
        self.made: list[str] = []
        self.marked: list[str] = []
        self.made_by: list[tuple[str, str, str]] = []

    async def _named(self, name: str, *, creating: bool) -> str | None:
        if name in self.known:
            return f"id-{name}"
        if not creating:
            return None
        self.made.append(name)
        self.known.add(name)
        return f"id-{name}"

    async def person_named(self, name: str, *, creating: bool) -> str | None:
        return await self._named(name, creating=creating)

    async def site_named(
        self, name: str, *, creating: bool, address: str | None = None
    ) -> str | None:
        return await self._named(name, creating=creating)

    async def tag_named(self, name: str, *, creating: bool) -> str | None:
        return await self._named(name, creating=creating)

    async def mark_pmv_creator(self, person_id: str) -> None:
        self.marked.append(person_id)

    async def mark_created_by_box(self, kind: str, local_id: str, source_id: str) -> None:
        self.made_by.append((kind, local_id, source_id))


class _Reindex:
    def __init__(self) -> None:
        self.told: list[str] = []

    async def touched(self, asset_id: str) -> None:
        self.told.append(asset_id)

    async def renamed(self) -> None:  # pragma: no cover
        raise AssertionError


def _writer(
    *,
    content: _Content | None = None,
    filing: _Filing | None = None,
    naming: _Naming | None = None,
    reindex: _Reindex | None = None,
) -> tuple[AssetWriter, _Content, _Filing, _Naming, _Reindex]:
    content = content or _Content()
    filing = filing or _Filing()
    naming = naming or _Naming()
    reindex = reindex or _Reindex()
    writer = AssetWriter(
        content=content,  # type: ignore[arg-type]
        filing=filing,
        naming=naming,
        reindex=reindex,  # type: ignore[arg-type]
    )
    return writer, content, filing, naming, reindex


async def test_people_put_on_a_file_are_told_once_and_a_write_with_none_tells_nobody() -> None:
    told: list[str] = []

    async def people_filed() -> None:
        told.append("people")

    writer = AssetWriter(
        content=_Content(),  # type: ignore[arg-type]
        filing=_Filing(),
        naming=_Naming({"Known"}),
        reindex=_Reindex(),  # type: ignore[arg-type]
        people_filed=people_filed,
    )

    await writer.write("a1", {"title": "A Clip"}, creating=False, actor=Actor.sift("stash"))
    await writer.write("a1", {"people": ["nobody-here"]}, creating=False, actor=Actor.sift("stash"))
    assert told == []

    await writer.write("a1", {"people": ["Known"]}, creating=False, actor=Actor.sift("stash"))
    assert told == ["people"]


async def test_it_reads_the_fields_a_stash_box_could_also_have_an_opinion_on() -> None:
    writer, *_ = _writer(
        content=_Content(
            _Asset(
                title="A Clip",
                release_date="1991-02-02",
                details="What it is about.",
                production_date="1991-01-01",
                site_code="SITE-1234",
                music="Somebody - A Track",
            )
        ),
        filing=_Filing(people=("p1",), tags=("t1",), site="s1"),
    )

    held = await writer.current("a1")

    assert held == {
        "title": "A Clip",
        "release_date": "1991-02-02",
        "details": "What it is about.",
        "production_date": "1991-01-01",
        "site_code": "SITE-1234",
        "music": "Somebody - A Track",
        "links": [],
        "people": ["p1"],
        "tags": ["t1"],
        "site": "s1",
        "accounts": [],
    }


async def test_a_field_with_nothing_in_it_is_left_out_rather_than_carried_as_empty() -> None:
    writer, *_ = _writer(content=_Content(_Asset()))

    held = await writer.current("a1")

    assert held == {"links": [], "people": [], "tags": [], "accounts": []}


async def test_a_file_sift_does_not_know_reads_as_nothing_rather_than_failing() -> None:
    writer, *_ = _writer(content=_Content(None))

    assert await writer.current("a1") == {
        "links": [],
        "people": [],
        "tags": [],
        "accounts": [],
    }


async def test_it_counts_the_names_this_library_does_not_have() -> None:
    writer, *_ = _writer(naming=_Naming({"Known"}))

    unknown = await writer.missing(
        {"people": ["Known", "New Person"], "tags": ["New Tag"], "site": "New Site"}
    )

    assert unknown == (
        Missing(name="New Person", kind="person"),
        Missing(name="New Tag", kind="tag"),
        Missing(name="New Site", kind="site"),
    )


async def test_counting_invents_nothing() -> None:
    writer, _, _, naming, _ = _writer(naming=_Naming())

    await writer.missing({"people": ["Somebody"], "site": "A Site"})

    assert naming.made == []


async def test_a_name_this_library_already_has_is_not_counted_as_one_to_invent() -> None:
    writer, *_ = _writer(naming=_Naming({"Jane", "beach", "A Site"}))

    unknown = await writer.missing({"people": ["Jane"], "tags": ["beach"], "site": "A Site"})

    assert unknown == ()


async def test_a_row_that_would_be_invented_twice_is_counted_once() -> None:
    writer, *_ = _writer(naming=_Naming())

    assert await writer.missing({"people": ["Jane", "Jane"]}) == (
        Missing(name="Jane", kind="person"),
    )


async def test_one_word_naming_two_kinds_of_row_is_two_answers() -> None:
    writer, *_ = _writer(naming=_Naming())

    assert await writer.missing({"people": ["Jane"], "tags": ["Jane"]}) == (
        Missing(name="Jane", kind="person"),
        Missing(name="Jane", kind="tag"),
    )


async def test_nothing_is_counted_from_a_field_that_is_not_a_list() -> None:
    writer, *_ = _writer(naming=_Naming())

    assert await writer.missing({"people": "Jane", "site": "   "}) == ()


@pytest.mark.parametrize(
    ("key", "offered", "landed"),
    [
        ("title", " A Clip ", "A Clip"),
        ("release_date", "1991-02-02", "1991-02-02"),
        ("details", "  What it is about.  ", "What it is about."),
        ("production_date", "1991-01-01", "1991-01-01"),
        ("site_code", "SITE-1234", "SITE-1234"),
        ("music", "Somebody - A Track", "Somebody - A Track"),
    ],
)
async def test_every_column_a_stash_box_may_fill_in_lands_where_the_record_reads_it(
    key: str, offered: str, landed: str
) -> None:
    writer, _, _, _, _ = _writer()

    written = await writer.write("a1", {key: offered}, creating=False, actor=Actor.sift("stash"))

    assert written == {key: 1}
    assert (await writer.current("a1"))[key] == landed


async def test_the_addresses_a_release_can_be_found_at_land_as_the_whole_list() -> None:
    writer, content, _, _, _ = _writer()
    content.links = ["https://example.test/one"]

    written = await writer.write(
        "a1",
        {"links": ["https://example.test/one", "https://example.test/two"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert written == {"links": 2}
    assert await writer.current("a1") == {
        "links": ["https://example.test/one", "https://example.test/two"],
        "people": [],
        "tags": [],
        "accounts": [],
    }


async def test_a_field_the_plan_did_not_decide_is_not_written() -> None:
    writer, content, _, _, _ = _writer(content=_Content(_Asset(release_date="1991-02-02")))

    await writer.write("a1", {"title": "A Clip"}, creating=False, actor=Actor.sift("stash"))

    assert content.asset is not None
    assert content.asset.release_date == "1991-02-02"


async def test_it_answers_with_the_fields_it_wrote_and_not_the_ones_it_was_handed() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming())

    written = await writer.write(
        "a1",
        {"title": "A Clip", "people": ["Orla Tennant"], "site": "A Site"},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert written == {"title": 1}
    assert (filing.attributed, filing.filed) == ([], [])


async def test_people_and_tags_are_marked_as_the_stash_boxes_doing() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming({"Jane", "beach"}))

    await writer.write(
        "a1", {"people": ["Jane"], "tags": ["beach"]}, creating=False, actor=Actor.sift("stash")
    )

    assert filing.attributed == [("id-Jane", IMPORTED)]
    assert filing.tagged == [("id-beach", IMPORTED)]


async def test_every_row_a_box_files_names_the_box_that_answered() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming({"Jane", "beach", "A Site", "Clips"}))
    answer = {
        "people": ["Jane"],
        "tags": ["beach"],
        "site": "A Site",
        "accounts": [{"site": "Clips", "handle": "jane", "url": ""}],
    }

    await writer.write("a1", answer, creating=False, actor=Actor.box("box-fansdb"))
    assert filing.boxes == ["box-fansdb"] * 4

    filing.boxes.clear()
    await writer.write("a2", answer, creating=False, actor=Actor.sift("stash"))
    assert filing.boxes and set(filing.boxes) == {None}


async def test_a_name_this_library_does_not_have_is_skipped_when_creating_was_not_asked_for() -> (
    None
):
    writer, _, filing, naming, _ = _writer(naming=_Naming())

    await writer.write(
        "a1", {"people": ["Jane"], "tags": ["beach"]}, creating=False, actor=Actor.sift("stash")
    )

    assert (filing.attributed, filing.tagged, naming.made) == ([], [], [])


async def test_creating_makes_the_rows_and_then_files_the_file_under_them() -> None:
    writer, _, filing, naming, _ = _writer(naming=_Naming())

    await writer.write(
        "a1", {"people": ["Jane"], "tags": ["beach"]}, creating=True, actor=Actor.sift("stash")
    )

    assert naming.made == ["Jane", "beach"]
    assert filing.attributed == [("id-Jane", IMPORTED)]
    assert filing.tagged == [("id-beach", IMPORTED)]


async def test_a_site_is_made_and_the_file_is_filed_under_it() -> None:
    writer, _, filing, naming, _ = _writer(naming=_Naming())

    await writer.write("a1", {"site": "A Site"}, creating=True, actor=Actor.sift("stash"))

    assert naming.made == ["A Site"]
    assert filing.filed == [("A Site", IMPORTED)]


async def test_a_site_this_run_may_not_invent_is_not_filed_under_either() -> None:
    writer, _, filing, naming, _ = _writer(naming=_Naming())

    written = await writer.write(
        "a1", {"site": "A Site"}, creating=False, actor=Actor.sift("stash")
    )

    assert (naming.made, filing.filed, written) == ([], [], {})


async def test_the_filing_is_read_back_as_what_the_file_is_now_under() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming({"A Site"}))

    await writer.write("a1", {"site": "A Site"}, creating=False, actor=Actor.sift("stash"))

    assert (await writer.current("a1"))["site"] == "A Site"
    assert filing.filed == [("A Site", IMPORTED)]


async def test_the_word_index_is_told_once_after_the_writes() -> None:
    writer, _, _, _, reindex = _writer(naming=_Naming({"Jane", "beach"}))

    await writer.write(
        "a1",
        {"title": "A Clip", "people": ["Jane"], "tags": ["beach"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert reindex.told == ["a1"]


async def test_a_name_that_is_only_spaces_is_not_a_name() -> None:
    writer, _, filing, naming, _ = _writer(naming=_Naming())

    await writer.write(
        "a1", {"people": ["   ", ""], "site": "  "}, creating=True, actor=Actor.sift("stash")
    )

    assert (naming.made, filing.attributed) == ([], [])


async def test_the_creator_an_answer_names_is_marked_and_nobody_else_is() -> None:
    writer, _, filing, naming, _ = _writer(
        naming=_Naming({"Bramble Cutwork", "Odette Varnley", "Sable Quintrell"})
    )

    written = await writer.write(
        "a1",
        {
            "creator": "Bramble Cutwork",
            "people": ["Bramble Cutwork", "Odette Varnley", "Sable Quintrell"],
        },
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert naming.marked == ["id-Bramble Cutwork"]
    assert filing.attributed == [
        ("id-Bramble Cutwork", IMPORTED),
        ("id-Odette Varnley", IMPORTED),
        ("id-Sable Quintrell", IMPORTED),
    ]
    assert "creator" in written


async def test_an_answer_that_names_no_creator_marks_nobody() -> None:
    writer, _, _, naming, _ = _writer(naming=_Naming({"Odette Varnley"}))

    written = await writer.write(
        "a1", {"people": ["Odette Varnley"]}, creating=False, actor=Actor.sift("stash")
    )

    assert naming.marked == []
    assert "creator" not in written


async def test_the_creator_is_matched_to_the_person_however_it_is_spelled() -> None:
    writer, _, _, naming, _ = _writer(naming=_Naming({"Bramble Cutwork"}))

    await writer.write(
        "a1",
        {"creator": "  bramble CUTWORK ", "people": ["Bramble Cutwork"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert naming.marked == ["id-Bramble Cutwork"]


async def test_a_creator_with_no_row_behind_them_is_not_marked() -> None:
    writer, _, filing, naming, _ = _writer(naming=_Naming())

    written = await writer.write(
        "a1",
        {"creator": "Bramble Cutwork", "people": ["Bramble Cutwork"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert (naming.marked, filing.attributed) == ([], [])
    assert "creator" not in written


async def test_a_creator_nobody_in_the_answer_is_named_as_is_not_marked() -> None:
    writer, _, _, naming, _ = _writer(naming=_Naming({"Bramble Cutwork", "Odette Varnley"}))

    await writer.write(
        "a1",
        {"creator": "Bramble Cutwork", "people": ["Odette Varnley"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert naming.marked == []


async def test_the_rows_an_answer_invented_are_recorded_against_the_box_that_invented_them() -> (
    None
):
    naming = _Naming({"Odette Varnley", "moonlit"})

    made = await record_who_invented(
        naming,
        invented=[
            ("person", "Odette Varnley"),
            ("tag", "moonlit"),
            ("site", "Nowhere At All"),
        ],
        box_id="box-one",
    )

    assert naming.made_by == [
        ("person", "id-Odette Varnley", "box-one"),
        ("tag", "id-moonlit", "box-one"),
    ]
    assert made == [
        Invented(kind="person", name="Odette Varnley", local_id="id-Odette Varnley"),
        Invented(kind="tag", name="moonlit", local_id="id-moonlit"),
    ]


def test_a_person_and_a_site_an_answer_invented_are_linked_by_the_boxs_own_id() -> None:
    record = FoundRecord(
        source_id="box-one",
        remote_id="scene-1",
        subject=Subject.ASSET,
        name="A Clip",
        refs={
            "person": {"Odette Varnley": "pf-1"},
            "site": {"Northlight Media": "st-1"},
            "tag": {"moonlit": "tg-1"},
        },
    )
    made = [
        Invented(kind="person", name="odette varnley", local_id="p1"),
        Invented(kind="person", name="Bramble Cutwork", local_id="p2"),
        Invented(kind="site", name="Northlight Media", local_id="s1"),
        Invented(kind="tag", name="moonlit", local_id="t1"),
    ]

    assert linkable(made, record, "box-one") == [
        ToLink(subject=Subject.PERSON, local_id="p1", box_id="box-one", remote_id="pf-1"),
        ToLink(subject=Subject.SITE, local_id="s1", box_id="box-one", remote_id="st-1"),
    ]


_ACCOUNT = {"site": "OnlyFans", "handle": "quillmoss", "url": "https://onlyfans.com/quillmoss"}


async def test_a_creator_is_filed_under_their_username_and_never_the_sites_nameless_row() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming({"OnlyFans", "Esme Wrenfield"}))

    written = await writer.write(
        "a1",
        {"accounts": [_ACCOUNT], "people": ["Esme Wrenfield"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert filing.usernames == [
        ("OnlyFans", "quillmoss", "https://onlyfans.com/quillmoss", IMPORTED, "id-Esme Wrenfield")
    ]
    assert filing.filed == []
    assert written["accounts"] == 1
    assert (await writer.current("a1"))["accounts"] == [_ACCOUNT]


async def test_a_username_already_filed_is_not_counted_again() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming({"OnlyFans"}))
    await writer.write("a1", {"accounts": [_ACCOUNT]}, creating=False, actor=Actor.sift("stash"))

    again = await writer.write(
        "a1", {"accounts": [_ACCOUNT]}, creating=False, actor=Actor.sift("stash")
    )

    assert "accounts" not in again
    assert len(filing.usernames) == 1


async def test_a_collaboration_links_the_username_to_nobody() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming({"OnlyFans", "Esme Wrenfield", "Jane Roe"}))

    await writer.write(
        "a1",
        {"accounts": [_ACCOUNT], "people": ["Esme Wrenfield", "Jane Roe"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert [one[4] for one in filing.usernames] == [None]


async def test_a_username_on_a_site_this_run_may_not_invent_is_not_filed() -> None:
    writer, _, filing, naming, _ = _writer(naming=_Naming())

    written = await writer.write(
        "a1", {"accounts": [_ACCOUNT]}, creating=False, actor=Actor.sift("stash")
    )

    assert (filing.usernames, naming.made, written) == ([], [], {})
    assert await writer.missing({"accounts": [_ACCOUNT]}) == (
        Missing(name="OnlyFans", kind=Subject.SITE.value),
    )


async def test_an_entry_with_no_name_is_never_filed() -> None:
    writer, _, filing, _, _ = _writer(naming=_Naming({"OnlyFans"}))

    await writer.write(
        "a1",
        {"accounts": [{"site": "OnlyFans", "handle": "  ", "url": ""}, "quillmoss"]},
        creating=True,
        actor=Actor.sift("stash"),
    )

    assert filing.usernames == []


async def test_taking_an_answer_back_clears_only_what_it_wrote_and_nothing_another_answer_says() -> (
    None
):
    asset = _Asset(title="A Better Name", release_date="2024-03-09", music="Blue - Marla Quist")
    writer, content, _filing, _naming, reindex = _writer(content=_Content(asset))
    content.links = ["https://a.example/1", "https://b.example/2", "https://mine.example/3"]
    offered = {
        "title": "A Better Name",
        "release_date": "2024-03-09",
        "details": "Not what the file holds",
        "music": "Blue - Marla Quist",
        "links": ["https://a.example/1", "https://b.example/2"],
    }
    still = [{"release_date": "2024-03-09", "links": ["https://b.example/2"]}]

    cleared, dropped = await writer.take_back_fields("a1", offered, still_said=still)

    assert cleared == {"title": "A Better Name", "music": "Blue - Marla Quist"}
    assert dropped == ["https://a.example/1"]
    assert (asset.title, asset.release_date, asset.music) == (None, "2024-03-09", None)
    assert content.links == ["https://b.example/2", "https://mine.example/3"]
    assert reindex.told == ["a1"]

    put = await writer.put_back_fields("a1", cleared, dropped)

    assert put == 3
    assert (asset.title, asset.music) == ("A Better Name", "Blue - Marla Quist")
    assert content.links == ["https://b.example/2", "https://mine.example/3", "https://a.example/1"]


async def test_putting_back_writes_only_into_an_empty_field_and_tells_nobody_when_nothing_moved() -> (
    None
):
    asset = _Asset(title="Typed since")
    writer, content, _filing, _naming, reindex = _writer(content=_Content(asset))
    content.links = ["https://a.example/1"]

    put = await writer.put_back_fields(
        "a1", {"title": "A Better Name", "not_a_column": "x"}, ["https://a.example/1"]
    )

    assert put == 0 and asset.title == "Typed since" and reindex.told == []
    cleared, dropped = await writer.take_back_fields("a1", {"links": []}, still_said=[])
    assert (cleared, dropped, reindex.told) == ({}, [], [])


async def test_a_file_gone_since_has_nothing_taken_back_or_put_back() -> None:
    writer, _content, _filing, _naming, reindex = _writer(content=_Content(None))
    assert await writer.take_back_fields("gone", {"title": "x"}, still_said=[]) == ({}, [])
    assert await writer.put_back_fields("gone", {"title": "x"}, ["https://a.example/1"]) == 0
    assert reindex.told == []
