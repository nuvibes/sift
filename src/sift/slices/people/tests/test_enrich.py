# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping

import pytest

from sift.kernel.access import Repository
from sift.kernel.access.catalog import (
    FiledAt,
    by_sift,
    ensure_site,
    filed_username,
    seed_site_username,
)
from sift.kernel.db import Database
from sift.kernel.enrichment import Missing
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.records import Subject
from sift.slices.people.enrich import PersonWriter, SiteWriter
from sift.slices.people.service import PeopleService

pytestmark = pytest.mark.anyio


class _Naming:
    def __init__(self, known: set[str] | None = None) -> None:
        self.known = set(known or ())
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

    async def mark_pmv_creator(self, person_id: str) -> None:  # pragma: no cover
        self.marked.append(person_id)

    async def mark_created_by_box(  # pragma: no cover
        self, kind: str, local_id: str, source_id: str
    ) -> None:
        self.made_by.append((kind, local_id, source_id))


def _list(held: Mapping[str, object], key: str) -> list[object]:
    value = held[key]
    assert isinstance(value, list)
    return value


def _texts(held: Mapping[str, object], key: str) -> list[str]:
    return sorted(str(one) for one in _list(held, key))


@pytest.fixture
async def service(temp_db: Database, access: Repository) -> PeopleService:
    await temp_db.initialize_schema()
    return PeopleService(temp_db, access)


async def _a_person(temp_db: Database, name: str = "Jane") -> str:
    person = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person, name)
    )
    return person


async def _address(temp_db: Database, site: str, url: str) -> None:
    await temp_db.execute(
        "INSERT INTO site_links (id, site_id, url, label, created_at) VALUES (?, ?, ?, NULL, 0)",
        (new_id(), site, url),
    )


async def _a_site(temp_db: Database, name: str = "SomeSite") -> str:
    site = new_id()
    await temp_db.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (site, name))
    return site


async def _a_tag(temp_db: Database, tag_id: str, name: str) -> None:
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (tag_id, name)
    )


async def _a_filed_username(
    temp_db: Database, site: str, handle: str, url: str | None = None
) -> str:
    _, username_id = await seed_site_username(
        temp_db, site=site, name=handle, url=url, made=by_sift("stash")
    )
    asset = new_id()
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, width, height, duration_ms, size_bytes,"
        " original_filename, added_at) VALUES (?, ?, 'video', 1920, 1080, 4000, 1, 'clip.mp4', 0)",
        (asset, f"digest-{asset}"),
    )
    await temp_db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", (asset, username_id)
    )
    return username_id


async def test_a_person_reads_their_lists_from_the_tables_the_lists_live_in(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    await service.add_alias(person, "JD")
    await service.add_link(person, "https://example.test/jane")
    writer = PersonWriter(service, _Naming())

    held = await writer.current(person)

    assert held["aliases"] == ["JD"]
    assert held["links"] == ["https://example.test/jane"]
    assert held["tags"] == []
    assert held["accounts"] == []


async def test_many_people_read_together_are_each_what_their_own_reads_say(
    service: PeopleService, temp_db: Database
) -> None:
    first = await _a_person(temp_db, "Esme Wrenfield")
    second = await _a_person(temp_db, "Bryn Calloway")
    alone = await _a_person(temp_db, "Cassia Lynn")
    await service.add_alias(first, "Wren")
    await service.add_alias(first, "Elina Sorrel")
    await service.add_alias(second, "Calloway")
    await service.add_link(first, "https://example.test/b")
    await service.add_link(first, "https://example.test/a")
    await _a_tag(temp_db, "tag-1", "Outdoor")
    await _a_tag(temp_db, "tag-2", "Beach")
    await service.tag_person(first, "tag-1")
    await service.tag_person(first, "tag-2")
    await service.tag_person(second, "tag-2")
    writer = PersonWriter(service, _Naming({"SomeSite"}))
    await writer.write(
        second,
        {"accounts": [{"site": "SomeSite", "handle": "bryncalloway", "url": "https://x.test/b"}]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    many = await writer.current_many([first, second, alone, "gone"])

    for person in (first, second, alone):
        one = dict(await service.person_record(person))
        one["aliases"] = [row.alias for row in await service.aliases_of(person)]
        one["links"] = [row.url for row in await service.links_of(person)]
        one["tags"] = [str(row["name"]) for row in await service.tags_of_person(person)]
        one["accounts"] = (await writer.current(person))["accounts"]
        assert many[person] == one
        assert await writer.current(person) == one
    assert "gone" not in many
    assert _texts(many[first], "tags") == ["Beach", "Outdoor"]


async def test_a_persons_usernames_are_read_back_as_the_site_the_name_and_the_address(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    await _a_filed_username(temp_db, "SomeSite", "esmewrenfield", "https://x.test/k")
    writer = PersonWriter(service, _Naming({"SomeSite"}))
    await writer.write(
        person,
        {"accounts": [{"site": "SomeSite", "handle": "esmewrenfield", "url": "https://x.test/k"}]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    held = await writer.current(person)

    assert held["accounts"] == [
        {"site": "SomeSite", "handle": "esmewrenfield", "url": "https://x.test/k"}
    ]


async def test_an_address_on_no_site_sift_can_name_is_kept_as_a_link_and_makes_nothing(
    service: PeopleService, temp_db: Database
) -> None:
    assert await filed_username(temp_db, site="  ", name="esmewrenfield") == FiledAt(None, None)
    person = await _a_person(temp_db)
    writer = PersonWriter(service, _Naming())

    await writer.write(
        person,
        {"accounts": [{"site": "  ", "handle": "esmewrenfield", "url": "https://x.test/k"}]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    links = await temp_db.fetch_all(
        "SELECT url, site_id FROM people_links WHERE person_id = ?", (person,)
    )
    assert [dict(one) for one in links] == [{"url": "https://x.test/k", "site_id": None}]
    assert await temp_db.fetch_one("SELECT 1 FROM usernames") is None
    assert await temp_db.fetch_one("SELECT 1 FROM sites") is None


async def test_a_person_is_never_among_the_names_an_answer_would_invent(
    service: PeopleService,
) -> None:
    writer = PersonWriter(service, _Naming())

    unknown = await writer.missing({"name": "Somebody Else", "tags": ["blonde"]})

    assert unknown == (Missing(name="blonde", kind="tag"),)


async def test_a_persons_usernames_never_ask_for_a_site(
    service: PeopleService,
) -> None:
    writer = PersonWriter(service, _Naming({"Known"}))

    unknown = await writer.missing(
        {
            "accounts": [
                {"site": "Known", "handle": "a"},
                {"site": "New", "handle": "b"},
                {"site": "New", "handle": "c"},
            ]
        }
    )

    assert unknown == ()


async def test_a_record_field_is_written_and_the_rest_of_the_record_is_left_alone(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    writer = PersonWriter(service, _Naming())
    await writer.write(
        person,
        {"birth_date": "1990-01-01", "country": "US"},
        creating=False,
        actor=Actor.sift("stash"),
    )

    await writer.write(person, {"country": "GB"}, creating=False, actor=Actor.sift("stash"))

    held = await writer.current(person)
    assert (held["birth_date"], held["country"]) == ("1990-01-01", "GB")


async def test_an_alias_is_added_rather_than_replacing_what_is_there(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    await service.add_alias(person, "JD")
    writer = PersonWriter(service, _Naming())

    await writer.write(person, {"aliases": ["Jane Doe"]}, creating=False, actor=Actor.sift("stash"))

    held = await writer.current(person)
    assert _texts(held, "aliases") == ["JD", "Jane Doe"]


async def test_an_alias_this_person_already_answers_to_is_not_an_error(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    await service.add_alias(person, "JD")
    writer = PersonWriter(service, _Naming())

    written = await writer.write(
        person, {"aliases": ["jd", "Jane Doe"]}, creating=False, actor=Actor.sift("stash")
    )

    held = await writer.current(person)
    assert _texts(held, "aliases") == ["JD", "Jane Doe"]
    assert "aliases" in written


async def test_a_list_field_whose_every_entry_was_already_held_is_not_counted_as_written(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    await service.add_alias(person, "JD")
    await service.add_link(person, "https://example.test/jane")
    writer = PersonWriter(service, _Naming())

    written = await writer.write(
        person,
        {"aliases": ["JD"], "links": ["https://example.test/jane"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert written == {}


async def test_a_tag_this_library_does_not_have_is_skipped_unless_creating_was_asked_for(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    naming = _Naming()
    writer = PersonWriter(service, naming)

    await writer.write(person, {"tags": ["blonde"]}, creating=False, actor=Actor.sift("stash"))

    assert naming.made == []
    assert (await writer.current(person))["tags"] == []


async def test_a_tag_is_made_and_put_on_when_creating_was_asked_for(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    tag = new_id()
    await _a_tag(temp_db, tag, "blonde")

    class _Real(_Naming):
        async def tag_named(self, name: str, *, creating: bool) -> str | None:
            self.made.append(name)
            return tag

    naming = _Real()
    writer = PersonWriter(service, naming)

    await writer.write(person, {"tags": ["blonde"]}, creating=True, actor=Actor.sift("stash"))

    assert naming.made == ["blonde"]
    assert (await writer.current(person))["tags"] == ["blonde"]


async def test_a_username_is_not_made_under_a_site_the_run_may_not_invent(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    writer = PersonWriter(service, _Naming())

    await writer.write(
        person,
        {"accounts": [{"site": "New Site", "handle": "esmewrenfield"}]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert (await writer.current(person))["accounts"] == []


async def test_a_username_entry_missing_its_site_or_its_name_is_dropped_and_the_rest_kept(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    await _a_filed_username(temp_db, "SomeSite", "esmewrenfield")
    writer = PersonWriter(service, _Naming({"SomeSite"}))

    await writer.write(
        person,
        {
            "accounts": [
                "not an entry at all",
                {"handle": "nobody knows where"},
                {"site": "SomeSite"},
                {"site": "SomeSite", "handle": "esmewrenfield"},
            ]
        },
        creating=False,
        actor=Actor.sift("stash"),
    )

    held = await writer.current(person)
    assert [str(one["handle"]) for one in _list(held, "accounts") if isinstance(one, dict)] == [
        "esmewrenfield"
    ]


async def test_an_address_on_a_host_this_library_lives_at_is_a_username_there(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    site = new_id()
    await temp_db.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (site, "Clipvault"))
    await _address(temp_db, site, "https://clipvault.example.test")
    await _a_filed_username(temp_db, "Clipvault", "esmewren")
    naming = _Naming({"Clipvault"})
    writer = PersonWriter(service, naming)
    values = {
        "accounts": [
            {"site": "", "handle": "esmewren", "url": "https://www.clipvault.example.test/esmewren"}
        ]
    }

    assert await writer.missing(values) == ()
    written = await writer.write(person, values, creating=False, actor=Actor.sift("stash"))

    assert written == {"accounts": 1}
    held = await writer.current(person)
    assert held["accounts"] == [
        {
            "site": "Clipvault",
            "handle": "esmewren",
            "url": "https://www.clipvault.example.test/esmewren",
        }
    ]
    assert naming.made == []


async def test_an_address_alone_makes_no_username_and_is_kept_as_a_link_on_its_site(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    site = await _a_site(temp_db, "Clipvault")
    naming = _Naming({"Clipvault"})
    writer = PersonWriter(service, naming)
    url = "https://clipvault.example.test/model/esmewren"

    written = await writer.write(
        person,
        {"accounts": [{"site": "Clipvault", "handle": "esmewren", "url": url}]},
        creating=True,
        actor=Actor.sift("stash"),
    )

    assert written == {"links": 1}
    assert (await writer.current(person))["accounts"] == []
    assert await temp_db.fetch_all("SELECT id FROM usernames") == []
    links = await temp_db.fetch_all("SELECT url, site_id FROM people_links")
    assert [(one["url"], one["site_id"]) for one in links] == [(url, site)]
    assert naming.made == []


async def test_an_address_on_a_site_nobody_has_made_makes_no_site(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    naming = _Naming()
    writer = PersonWriter(service, naming)

    written = await writer.write(
        person,
        {
            "accounts": [
                {"site": "New Site", "handle": "esmewren", "url": "https://n.test/esmewren"}
            ]
        },
        creating=True,
        actor=Actor.sift("stash"),
    )

    assert written == {"links": 1}
    assert naming.made == []
    assert await temp_db.fetch_all("SELECT id FROM sites") == []


async def test_an_address_on_no_site_anybody_knows_is_a_link_and_makes_no_site(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    naming = _Naming()
    writer = PersonWriter(service, naming)
    values = {
        "accounts": [
            {"site": "", "handle": "esmewren", "url": "https://agency.example.test/talent/esmewren"}
        ]
    }

    assert await writer.missing(values) == ()
    written = await writer.write(person, values, creating=True, actor=Actor.sift("stash"))

    assert written == {"links": 1}
    held = await writer.current(person)
    assert held["accounts"] == []
    assert held["links"] == ["https://agency.example.test/talent/esmewren"]
    assert naming.made == []
    assert await temp_db.fetch_all("SELECT id FROM sites") == []


@pytest.mark.parametrize(
    ("name", "address"),
    [
        ("Clipvault", "https://agency.example.test/about/clipvault"),
        ("Modeling Agency", "https://agency.example.test"),
    ],
)
async def test_a_page_about_a_site_or_a_label_is_not_where_a_username_goes(
    service: PeopleService, temp_db: Database, name: str, address: str
) -> None:
    person = await _a_person(temp_db)
    site = new_id()
    await temp_db.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (site, name))
    await _address(temp_db, site, address)
    writer = PersonWriter(service, _Naming({name}))
    url = "https://agency.example.test/talent/esmewren"

    written = await writer.write(
        person,
        {"accounts": [{"site": "", "handle": "esmewren", "url": url}]},
        creating=True,
        actor=Actor.sift("stash"),
    )

    assert written == {"links": 1}
    assert (await writer.current(person))["accounts"] == []


async def test_a_list_field_that_is_not_a_list_writes_nothing(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    writer = PersonWriter(service, _Naming())

    await writer.write(
        person,
        {"aliases": "JD", "links": 7, "accounts": "nowhere"},
        creating=False,
        actor=Actor.sift("stash"),
    )

    held = await writer.current(person)
    assert (held["aliases"], held["links"], held["accounts"]) == ([], [], [])


async def test_a_site_reads_its_lists_from_their_own_tables(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)
    await service.add_site_link(site, "https://example.test/site")
    await service.add_site_alias(site, "Elsewhere")
    writer = SiteWriter(service, _Naming())

    held = await writer.current(site)

    assert held["links"] == ["https://example.test/site"]
    assert held["aliases"] == ["Elsewhere"]
    assert held["tags"] == []


async def test_a_sites_tags_are_the_only_thing_it_could_have_to_invent(
    service: PeopleService,
) -> None:
    writer = SiteWriter(service, _Naming({"known"}))

    assert await writer.missing({"tags": ["known", "new", "new"]}) == (
        Missing(name="new", kind="tag"),
    )


async def test_a_sites_record_is_written_and_its_lists_are_added_to(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)
    await service.add_site_alias(site, "Elsewhere")
    writer = SiteWriter(service, _Naming())

    await writer.write(
        site,
        {"details": "A note.", "aliases": ["Otherwhere"], "links": ["https://example.test/site"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    held = await writer.current(site)
    assert _texts(held, "aliases") == ["Elsewhere", "Otherwhere"]
    assert held["links"] == ["https://example.test/site"]
    row = await temp_db.fetch_one("SELECT notes FROM sites WHERE id = ?", (site,))
    assert row is not None
    assert row["notes"] == "A note."


async def test_a_persons_addresses_are_added_rather_than_replacing_what_is_there(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    await service.add_link(person, "https://example.test/one")
    writer = PersonWriter(service, _Naming())

    await writer.write(
        person, {"links": ["https://example.test/two"]}, creating=False, actor=Actor.sift("stash")
    )

    held = await writer.current(person)
    assert _texts(held, "links") == [
        "https://example.test/one",
        "https://example.test/two",
    ]


async def test_a_tag_a_person_already_carries_is_not_counted_as_one_to_invent(
    service: PeopleService, temp_db: Database
) -> None:
    writer = PersonWriter(service, _Naming({"blonde"}))

    assert await writer.missing({"tags": ["blonde", "blonde"]}) == ()


async def test_a_sites_tag_is_made_and_put_on_when_creating_was_asked_for(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)
    tag = new_id()
    await _a_tag(temp_db, tag, "adult")

    class _Real(_Naming):
        async def tag_named(self, name: str, *, creating: bool) -> str | None:
            self.made.append(name)
            return tag

    writer = SiteWriter(service, _Real())

    await writer.write(site, {"tags": ["adult"]}, creating=True, actor=Actor.sift("stash"))

    assert (await writer.current(site))["tags"] == ["adult"]


async def test_a_sites_tag_is_skipped_unless_creating_was_asked_for(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)
    naming = _Naming()
    writer = SiteWriter(service, naming)

    await writer.write(site, {"tags": ["adult"]}, creating=False, actor=Actor.sift("stash"))

    assert (await writer.current(site))["tags"] == []


class _Minting(_Naming):
    def __init__(self, database: Database, known: set[str] | None = None) -> None:
        super().__init__(known)
        self._db = database

    async def site_named(
        self, name: str, *, creating: bool, address: str | None = None
    ) -> str | None:
        row = await self._db.fetch_one("SELECT id FROM sites WHERE name = ?", (name,))
        if row is not None:
            return str(row["id"])
        if not creating:
            return None
        self.made.append(name)
        return await ensure_site(self._db, name, made=by_sift("stash"))


async def _maker_of(temp_db: Database, name: str) -> tuple[object, object]:
    row = await temp_db.fetch_one(
        "SELECT created_by_kind, created_by_user_id FROM sites WHERE name = ?", (name,)
    )
    assert row is not None
    return row["created_by_kind"], row["created_by_user_id"]


async def test_a_parent_a_box_names_is_one_more_site_it_could_invent(
    service: PeopleService,
) -> None:
    writer = SiteWriter(service, _Naming({"Northlight Group"}))

    assert await writer.missing({"parent": "Harbour Network"}) == (
        Missing(name="Harbour Network", kind="site"),
    )
    assert await writer.missing({"parent": "Northlight Group"}) == ()


async def test_a_parent_a_box_names_is_made_through_the_naming_and_only_when_allowed(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)
    naming = _Minting(temp_db)
    writer = SiteWriter(service, naming)

    refused = await writer.write(
        site, {"parent": "Harbour Network"}, creating=False, actor=Actor.box("b1")
    )
    assert "parent" not in refused
    assert "parent" not in await service.site_record(site)

    written = await writer.write(
        site,
        {"parent": "Harbour Network"},
        creating=frozenset({("site", "Harbour Network")}),
        actor=Actor.box("b1"),
    )
    assert written == {"parent": 1}
    assert naming.made == ["Harbour Network"]
    assert (await service.site_record(site))["parent"] == "Harbour Network"
    assert await _maker_of(temp_db, "Harbour Network") == ("sift", None)


async def test_a_parent_a_box_names_that_would_make_a_loop_is_dropped(
    service: PeopleService, temp_db: Database
) -> None:
    parent = await _a_site(temp_db, "Harbour Network")
    child = await _a_site(temp_db, "Harbour Films")
    await temp_db.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (parent, child))
    writer = SiteWriter(service, _Minting(temp_db))

    written = await writer.write(
        parent,
        {"parent": "Harbour Films"},
        creating=frozenset({("site", "Harbour Films")}),
        actor=Actor.box("b1"),
    )
    assert written == {}
    assert "parent" not in await service.site_record(parent)

    itself = await writer.write(
        parent,
        {"parent": "Harbour Network"},
        creating=frozenset({("site", "Harbour Network")}),
        actor=Actor.box("b1"),
    )
    assert itself == {}
    assert "parent" not in await service.site_record(parent)


async def test_a_parent_somebody_takes_on_reconcile_is_theirs(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)
    writer = SiteWriter(service, _Minting(temp_db))

    await writer.write(site, {"parent": "Quill House"}, creating=False, actor=Actor.user("u1"))

    assert await _maker_of(temp_db, "Quill House") == ("user", "u1")


async def test_each_writer_says_which_subject_it_owns(service: PeopleService) -> None:
    assert PersonWriter(service, _Naming()).subject is Subject.PERSON
    assert SiteWriter(service, _Naming()).subject is Subject.SITE


async def test_a_name_and_notes_are_counted_beside_the_record_columns(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    writer = PersonWriter(service, _Naming())

    written = await writer.write(
        person,
        {"name": "Jane Doe", "details": "A note.", "country": "US"},
        creating=False,
        actor=Actor.sift("stash"),
    )

    assert sorted(written) == ["country", "details", "name"]
    held = await writer.current(person)
    assert (held["name"], held["details"], held["country"]) == ("Jane Doe", "A note.", "US")


async def test_two_tags_landing_on_a_person_are_still_one_field_written(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    ids = {"blonde": new_id(), "freckled": new_id()}
    for name, tag_id in ids.items():
        await _a_tag(temp_db, tag_id, name)

    class _Real(_Naming):
        async def tag_named(self, name: str, *, creating: bool) -> str | None:
            return ids.get(name)

    writer = PersonWriter(service, _Real())

    written = await writer.write(
        person, {"tags": list(ids)}, creating=True, actor=Actor.sift("stash")
    )

    assert written == {"tags": 2}
    assert _texts(await writer.current(person), "tags") == ["blonde", "freckled"]


async def test_two_tags_landing_on_a_site_are_still_one_field_written(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)
    ids = {"adult": new_id(), "amateur": new_id()}
    for name, tag_id in ids.items():
        await _a_tag(temp_db, tag_id, name)

    class _Real(_Naming):
        async def tag_named(self, name: str, *, creating: bool) -> str | None:
            return ids.get(name)

    writer = SiteWriter(service, _Real())

    written = await writer.write(
        site, {"tags": list(ids)}, creating=True, actor=Actor.sift("stash")
    )

    assert written == {"tags": 2}
    assert _texts(await writer.current(site), "tags") == ["adult", "amateur"]


async def test_an_address_the_person_already_holds_is_not_counted_again(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)
    writer = PersonWriter(service, _Naming())
    values = {
        "accounts": [
            {"site": "", "handle": "esmewren", "url": "https://agency.example.test/talent/esmewren"}
        ]
    }
    assert await writer.write(person, values, creating=False, actor=Actor.sift("stash")) == {
        "links": 1
    }

    again = await writer.write(person, values, creating=False, actor=Actor.sift("stash"))

    assert "links" not in again
    assert (await writer.current(person))["links"] == [
        "https://agency.example.test/talent/esmewren"
    ]


async def test_asking_about_nobody_reads_nothing(
    service: PeopleService, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:

    async def _no_reads(*_: object) -> object:
        raise AssertionError("a read was made for an empty list")

    monkeypatch.setattr(temp_db, "fetch_all", _no_reads)

    assert await PersonWriter(service, _Naming()).current_many([]) == {}


def test_a_site_invented_by_an_act_of_neither_a_user_nor_a_named_pass_says_so_as_unsaid() -> None:
    from sift.kernel.access.catalog import MADE_UNSAID, by_sift
    from sift.kernel.access.catalog import by_user as made_by_user
    from sift.slices.people.service_base import _made_by

    assert _made_by(Actor.user("u-1")) == made_by_user("u-1")
    assert _made_by(Actor.sift("stash")) == by_sift("stash")
    assert _made_by(Actor.sift()) == MADE_UNSAID
    assert _made_by(Actor.box("a-box")) == MADE_UNSAID
