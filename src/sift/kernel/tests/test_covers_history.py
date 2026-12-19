# SPDX-License-Identifier: AGPL-3.0-or-later
"""A History line goes out with its "Show each" people carrying the covers this viewer may see."""

from __future__ import annotations

import pytest

from sift.kernel.access import Role, ShownCover, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history import Actor, Detail, Event, Link
from sift.kernel.covers import history_covered

pytestmark = pytest.mark.unit

ME = Viewer(id="01HX000000000000000000ME01", role=Role.ADMIN)


class _People:
    def __init__(self) -> None:
        self.asked: list[list[str]] = []

    async def people_covers(self, viewer: Viewer, ids: list[str]) -> dict[str, ShownCover]:
        self.asked.append(ids)
        return {"p1": ShownCover(id="p1", cover_asset_id="a-1")}


async def test_history_lines_carry_each_persons_cover_and_a_bare_line_stays_bare() -> None:
    named = Event(
        at=1_700_000_000,
        actor=Actor.SIFT,
        actor_name=None,
        kind="named",
        pieces=say.said("Sift named ", say.thing("person", "p1", "Ada Lumen"), " here"),
        detail=(
            Detail(
                kind="person",
                words="2 people",
                links=(
                    Link(kind="person", id="p1", name="Ada Lumen"),
                    Link(kind="person", id="p2", name="Ada Fennimore"),
                ),
            ),
        ),
    )
    bare = Event(
        at=None, actor=Actor.SOMEBODY, actor_name=None, kind="added", pieces=say.said("Added")
    )
    people = _People()

    first, second = await history_covered(people, ME, [named, bare])  # type: ignore[arg-type]

    assert people.asked == [["p1", "p2"]]
    ada, bea = first.detail[0].entries
    assert (ada.pictured, ada.cover_asset_id) == (True, "a-1")
    assert (bea.pictured, bea.cover_asset_id) == (False, None)
    assert second.detail == [] and [one.text for one in second.pieces] == ["Added"]


class _Tags:
    async def tag_covers(self, viewer: Viewer, ids: list[str]) -> dict[str, ShownCover]:
        return {one: ShownCover(id=one, cover_upload_id="u-1") for one in ids}


async def test_a_page_of_tags_alone_reads_only_the_tags_covers() -> None:
    tagged = Event(
        at=1_700_000_000,
        actor=Actor.SIFT,
        actor_name=None,
        kind="tagged",
        pieces=say.said("Tagged"),
        detail=(
            Detail(kind="tag", words="1 tag", links=(Link(kind="tag", id="t1", name="Dusk"),)),
        ),
    )

    # A stub with no people read: asking for one would raise.
    (line,) = await history_covered(_Tags(), ME, [tagged])  # type: ignore[arg-type]

    (dusk,) = line.detail[0].entries
    assert (dusk.pictured, dusk.cover_upload_id) == (True, "u-1")
