# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses

import pytest
from pydantic import ConfigDict

from sift.kernel.access import sentences as say
from sift.kernel.access.catalog import EntityMaker
from sift.kernel.access.history import Actor, Detail, Event, Link, Undo
from sift.kernel.access.sentences_ledger import Group
from sift.kernel.wire import (
    FilterProblem,
    HistoryLink,
    Wire,
    details_on,
    filter_problems,
    history_event,
    link_of,
    made_by_wire,
)

pytestmark = pytest.mark.unit


class Reply(Wire):
    id: str
    count: int = 0
    name: str | None = None


class Strict(Wire):
    model_config = ConfigDict(extra="forbid")

    id: str
    count: int = 0


def test_a_field_with_a_default_is_still_described_as_sent() -> None:
    schema = Reply.model_json_schema(mode="serialization")

    assert set(schema["required"]) == {"id", "count", "name"}


def test_a_nullable_field_is_described_as_sent_and_still_allowed_to_be_null() -> None:
    schema = Reply.model_json_schema(mode="serialization")

    assert "name" in schema["required"]
    assert {"type": "null"} in schema["properties"]["name"]["anyOf"]


def test_what_a_request_needs_is_left_exactly_as_it_was() -> None:
    schema = Reply.model_json_schema(mode="validation")

    assert schema["required"] == ["id"]


def test_a_setting_of_its_own_merges_rather_than_replacing() -> None:
    assert Strict.model_config["extra"] == "forbid"
    assert Strict.model_config["json_schema_serialization_defaults_required"] is True
    assert set(Strict.model_json_schema(mode="serialization")["required"]) == {"id", "count"}


def test_a_maker_crosses_the_wire_whole() -> None:
    made = made_by_wire(
        EntityMaker(
            actor=Actor.STASH_BOX,
            via="stash",
            box_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
            box_name="A Box",
            box_slug="a-box",
        )
    )

    assert made.model_dump() == {
        "kind": "stash_box",
        "via": "stash",
        "act": None,
        "box_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV",
        "box_name": "A Box",
        "box_slug": "a-box",
        "user_name": None,
    }
    produced = made_by_wire(EntityMaker(actor=Actor.SIFT, via="produced", act="compress"))
    assert produced.model_dump() == {
        "kind": "sift",
        "via": "produced",
        "act": "compress",
        "box_id": None,
        "box_name": None,
        "box_slug": None,
        "user_name": None,
    }


def test_an_event_carries_its_links_its_groups_and_its_receipt() -> None:
    event = Event(
        at=1_700_000_000,
        actor=Actor.SIFT,
        actor_name=None,
        kind="named",
        pieces=say.said("Sift named ", say.thing("person", "p1", "Ada Lumen"), " here"),
        undo=Undo(kind="decision", id="01ARZ3NDEKTSV4RRFFQ69G5FAW"),
        reversed=True,
        detail=(
            Detail(
                kind="person",
                words="2 people",
                links=(
                    Link(kind="person", id="p1", name="Ada Lumen"),
                    Link(
                        kind="person", id="p2", name="Bex Corrow", href="/organize/known-people/p2"
                    ),
                ),
            ),
        ),
        via="faces",
        how=None,
        receipt="01ARZ3NDEKTSV4RRFFQ69G5FAX",
    )

    crossed = history_event(event)

    assert crossed.actor == "sift"
    assert crossed.reversed is True
    assert crossed.undo is not None
    assert (crossed.undo.kind, crossed.undo.id) == ("decision", "01ARZ3NDEKTSV4RRFFQ69G5FAW")
    assert crossed.what == "Sift named Ada Lumen here"
    assert [(one.text, one.kind, one.id) for one in crossed.pieces] == [
        ("Sift named ", None, None),
        ("Ada Lumen", "person", "p1"),
        (" here", None, None),
    ]
    assert crossed.means == "A Person was named"
    assert [group.words for group in crossed.detail] == ["2 people"]
    assert [one.href for one in crossed.detail[0].entries] == [None, "/organize/known-people/p2"]
    assert crossed.receipt == "01ARZ3NDEKTSV4RRFFQ69G5FAX"
    assert crossed.via == "faces"


def test_an_event_with_nothing_to_take_back_carries_no_undo_point() -> None:
    crossed = history_event(
        Event(
            at=None,
            actor=Actor.SOMEBODY,
            actor_name=None,
            kind="added",
            pieces=say.said("Added"),
        )
    )

    assert crossed.undo is None
    assert [one.text for one in crossed.pieces] == ["Added"]
    assert crossed.detail == []
    assert crossed.at is None


def test_a_link_crosses_the_wire_field_for_field() -> None:
    link = Link(kind="file", id="asset-9", name="clip.mp4", href="/browse?in=x", gone=True)

    sent = link_of(link)

    assert set(HistoryLink.model_fields) == {one.name for one in dataclasses.fields(Link)}
    assert sent.model_dump() == dataclasses.asdict(link)


def test_each_filter_problem_crosses_with_its_field_its_reason_and_its_kind() -> None:
    sent = filter_problems(
        [
            ("width", "tall", "Enter a number.", "value"),
            ("", "", "Use at most 32 filters.", "too_many"),
        ]
    )

    assert sent == [
        FilterProblem(field="width", value="tall", reason="Enter a number.", kind="value"),
        FilterProblem(field="", value="", reason="Use at most 32 filters.", kind="too_many"),
    ]
    assert filter_problems([]) == []


def test_what_a_line_counts_opens_to_each_thing_under_the_lines_own_words() -> None:
    sent = details_on(
        [
            Group(
                kind="person",
                words="2 people",
                things=(
                    say.thing("person", "p1", "Ada Lumen"),
                    say.thing("person", "p2", "Bex Corrow", href="/people/p2", gone=True),
                ),
            )
        ]
    )

    assert [one.model_dump() for one in sent] == [
        {
            "kind": "person",
            "words": "2 people",
            "entries": [
                {"kind": "person", "id": "p1", "name": "Ada Lumen", "href": None, "gone": False},
                {
                    "kind": "person",
                    "id": "p2",
                    "name": "Bex Corrow",
                    "href": "/people/p2",
                    "gone": True,
                },
            ],
        }
    ]
