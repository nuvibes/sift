# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.access import Repository
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.records import Subject
from sift.slices.tags_ratings.enrich import TagWriter
from sift.slices.tags_ratings.service import TagService

pytestmark = pytest.mark.anyio


@pytest.fixture
async def writer(temp_db: Database, access: Repository) -> TagWriter:
    await temp_db.initialize_schema()
    return TagWriter(TagService(temp_db, access))


async def _a_tag(temp_db: Database, name: str = "beach") -> str:
    tag_id = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (tag_id, name)
    )
    return tag_id


async def test_it_writes_the_subject_the_seam_asks_it_about(writer: TagWriter) -> None:
    assert writer.subject is Subject.TAG


async def test_a_tag_nobody_has_described_reads_as_an_empty_record(
    writer: TagWriter, temp_db: Database
) -> None:
    tag = await _a_tag(temp_db)

    assert await writer.current(tag) == {}
    assert await writer.current(new_id()) == {}


async def test_a_tags_words_are_words_so_an_import_invents_nothing(writer: TagWriter) -> None:
    assert await writer.missing({"category": "Location", "aliases": ["seaside"]}) == ()


async def test_an_import_that_mentions_one_field_leaves_the_other_two_alone(
    writer: TagWriter, temp_db: Database
) -> None:
    tag = await _a_tag(temp_db)
    await writer.write(
        tag,
        {"description": "Sand.", "category": "Location", "aliases": ["seaside"]},
        creating=False,
        actor=Actor.sift("stash"),
    )

    await writer.write(tag, {"category": "Place"}, creating=False, actor=Actor.sift("stash"))

    assert await writer.current(tag) == {
        "description": "Sand.",
        "category": "Place",
        "aliases": ["seaside"],
    }


async def test_the_list_that_arrives_is_the_whole_list(
    writer: TagWriter, temp_db: Database
) -> None:
    tag = await _a_tag(temp_db)
    await writer.write(tag, {"aliases": ["seaside"]}, creating=False, actor=Actor.sift("stash"))

    await writer.write(
        tag, {"aliases": ["seaside", "shore"]}, creating=False, actor=Actor.sift("stash")
    )

    assert await writer.current(tag) == {"aliases": ["seaside", "shore"]}


async def test_an_offered_alias_that_is_only_spaces_is_dropped(
    writer: TagWriter, temp_db: Database
) -> None:
    tag = await _a_tag(temp_db)

    await writer.write(
        tag, {"aliases": ["seaside", "   ", ""]}, creating=False, actor=Actor.sift("stash")
    )

    assert await writer.current(tag) == {"aliases": ["seaside"]}


async def test_an_offer_that_is_not_a_list_leaves_the_aliases_where_they_were(
    writer: TagWriter, temp_db: Database
) -> None:
    tag = await _a_tag(temp_db)
    await writer.write(tag, {"aliases": ["seaside"]}, creating=False, actor=Actor.sift("stash"))

    await writer.write(tag, {"aliases": "shore"}, creating=False, actor=Actor.sift("stash"))

    assert await writer.current(tag) == {"aliases": ["seaside"]}


async def test_creating_is_part_of_the_shape_and_changes_nothing_here(
    writer: TagWriter, temp_db: Database
) -> None:
    tag = await _a_tag(temp_db)

    await writer.write(tag, {"description": "Sand."}, creating=True, actor=Actor.sift("stash"))

    assert await writer.current(tag) == {"description": "Sand."}


async def test_an_import_writes_no_edited_event_of_its_own(
    writer: TagWriter, temp_db: Database, access: Repository
) -> None:
    tag = await _a_tag(temp_db)
    await writer.write(
        tag,
        {"aliases": ["seaside"], "category": "Location"},
        creating=False,
        actor=Actor.sift("stash"),
    )
    assert await writer.current(tag) == {"category": "Location", "aliases": ["seaside"]}
    assert await _edited(temp_db, tag) == 0

    await TagService(temp_db, access).set_record(
        tag,
        description=None,
        category="Place",
        aliases=["seaside"],
        parent=None,
        actor=Actor.sift("stash"),
    )
    assert await _edited(temp_db, tag) == 1


async def _edited(temp_db: Database, tag_id: str) -> int:
    row = await temp_db.fetch_one(
        "SELECT COUNT(*) AS n FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'edited' AND s.kind = 'tag' AND s.subject_id = ?",
        (tag_id,),
    )
    assert row is not None
    return int(row["n"])
