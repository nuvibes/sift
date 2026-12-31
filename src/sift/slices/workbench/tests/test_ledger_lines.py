# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parts of one feed line the route assembles itself, asked of the helpers directly.

The feed over HTTP is `test_ledger_route.py`; what is here is the handful of decisions the route
makes on the way to a line that a seeded page would have to be built very carefully to reach: who a
doer with no name left is said to be, which files a face match asks the figures of, how many of a
folded press's things are listed, what a fold's "Show each" opens to, and what a setting retired
into others is called.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from sift.kernel import settings_registry as registry
from sift.kernel.access import Role, ShownCover, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history_events import FEED_FOLD_SHOWN, LedgerEvent, Thing
from sift.kernel.access.history_feed import Press
from sift.kernel.covers import covered_lines
from sift.kernel.serving import face_version
from sift.slices.workbench.models import (
    LedgerActorView,
    LedgerDetail,
    LedgerEventView,
    LedgerLink,
    LedgerThingView,
)
from sift.slices.workbench.router import (
    _by,
    _detail,
    _face_pairs,
    _piece,
    _setting_label,
    _shown,
    _with_fold,
)

pytestmark = pytest.mark.unit

ME = Viewer(id="01HX000000000000000000ME01", role=Role.ADMIN)


def _event(
    *,
    verb: str = "linked",
    actor_kind: str | None = "sift",
    actor_id: str | None = "faces",
    object_kind: str = "person",
    subjects: tuple[Thing, ...] = (),
) -> LedgerEvent:
    return LedgerEvent(
        id="01HX00000000000000000EVT01",
        at=0,
        verb=verb,
        actor_kind=actor_kind,
        actor_id=actor_id,
        user_id=None,
        object=Thing(kind=object_kind, id="01HX0000000000000000PERSON"),
        count=None,
        queue="ledger",
        payload="{}",
        title="",
        detail="",
        reversed_at=None,
        subjects=subjects,
    )


def test_a_user_since_deleted_is_said_to_be_gone_rather_than_printed_as_an_id() -> None:
    gone = LedgerActorView(kind="user", id="01HX00000000000000000GONE1", name=None)
    assert _by(gone, ME) == "A deleted user"
    assert _by(LedgerActorView(kind="user", id=ME.id, name="me"), ME) == say.YOU


def test_a_stash_box_is_named_and_one_since_removed_is_still_a_stash_box() -> None:
    assert _by(LedgerActorView(kind="box", id="b", name="StashDB"), ME) == "StashDB"
    assert _by(LedgerActorView(kind="box", id="b", name=None), ME) == say.A_STASH_BOX


def test_only_a_face_match_asks_after_the_figures_of_its_files() -> None:
    """The how-sure figures belong to Sift recognizing somebody from a face and nothing else; the
    pairs asked for are that event's files with the person it named."""
    files = (Thing(kind="asset", id="a1"), Thing(kind="asset", id="a2"), Thing(kind="tag", id="t"))
    matched = _event(subjects=files)
    by_hand = _event(actor_kind="user", actor_id=ME.id, subjects=files)
    assert _face_pairs([matched, by_hand]) == [
        ("a1", "01HX0000000000000000PERSON"),
        ("a2", "01HX0000000000000000PERSON"),
    ]


def test_a_folded_press_lists_the_page_of_each_kind_the_reader_gave() -> None:
    """The reader gives a page of each kind (`history_feed.Press`); where the files are paged, the
    first page of them by id, listed after the other kinds and never twice."""
    files = tuple(Thing(kind="asset", id=f"a{at:03d}") for at in range(FEED_FOLD_SHOWN))
    press = Press(
        event=_event(),
        folded=2,
        subjects=(Thing(kind="tag", id="t"),),
        subject_counts={"asset": FEED_FOLD_SHOWN + 5, "tag": 1},
        first_files=files,
    )
    _objects, subjects = _shown(press)
    assert [one.id for one in subjects] == ["t", *(one.id for one in files)]


def test_a_folded_press_over_more_files_than_a_page_says_how_many_the_client_pages() -> None:
    """The line lists the first page of files; the rest are paged in by the count it carries."""
    files = tuple(Thing(kind="asset", id=f"a{at:03d}") for at in range(FEED_FOLD_SHOWN + 5))
    press = Press(
        event=_event(subjects=files),
        folded=2,
        subject_counts={"asset": len(files)},
        first_files=files[:FEED_FOLD_SHOWN],
    )
    view = LedgerEventView(id="e", at=0, actor=LedgerActorView(kind="sift"))

    drawn = _with_fold(press, view, ME, {}, {}, {})

    assert drawn.files == FEED_FOLD_SHOWN + 5
    assert drawn.count is None


def test_a_line_that_counts_its_fields_opens_to_the_fields_it_counted() -> None:
    said = say.Said(pieces=(), folded=("5 details", ("Name", "Notes")))
    (detail,) = _detail(said)
    assert (detail.kind, detail.words) == ("field", "5 details")
    assert [one.name for one in detail.entries] == ["Name", "Notes"]


def test_a_person_deleted_since_reads_as_words_and_is_listed_as_gone() -> None:
    """The line says "Esme Wrenfield (since deleted)" in plain words, as every History line does;
    "Show each" lists her struck through under her kind, as a gone file is, never as a link."""
    view = LedgerThingView(kind="person", id="p-gone", name="Esme Wrenfield")
    piece = _piece(view)
    assert say.said("Sift named ", piece) == (
        say.Piece("Sift named Esme Wrenfield (since deleted)"),
    )
    present = _piece(LedgerThingView(kind="person", id="p-1", name="Ada", href="/people/p-1"))
    said = say.Said(
        pieces=(), groups=(say.Group(kind="person", words="2 people", things=(piece, present)),)
    )
    (detail,) = _detail(said)
    gone, there = detail.entries
    assert (gone.kind, gone.id, gone.gone, gone.href) == ("person", "p-gone", True, None)
    assert gone.name == "Esme Wrenfield (since deleted)"
    assert (there.kind, there.id, there.gone, there.href) == ("person", "p-1", False, "/people/p-1")


class _Covers:
    """The two scoped reads `covered_lines` asks, counted, answering from what was put in."""

    def __init__(self, people: dict[str, ShownCover], tags: dict[str, ShownCover]) -> None:
        self.people, self.tags, self.asked = people, tags, 0

    async def people_covers(self, viewer: Viewer, ids: list[str]) -> dict[str, ShownCover]:
        self.asked += 1
        return {key: one for key, one in self.people.items() if key in ids}

    async def tag_covers(self, viewer: Viewer, ids: list[str]) -> dict[str, ShownCover]:
        self.asked += 1
        return {key: one for key, one in self.tags.items() if key in ids}


def _item(*entries: LedgerLink) -> LedgerEventView:
    return LedgerEventView(
        id="e",
        at=0,
        actor=LedgerActorView(kind="sift"),
        detail=[LedgerDetail(kind="person", words="people", entries=list(entries))],
    )


async def test_show_each_carries_each_cover_read_once_a_kind_for_the_whole_page() -> None:
    """A chip asks for a picture only where there is one: a person with a cover carries it and the
    reader's token, one with none says so, one this viewer may not see says so too, and a gone one
    and a Site are left as they were. Two pages' people are one read."""
    covers = _Covers(
        people={
            "p-1": ShownCover(id="p-1", cover_asset_id="a-9"),
            "p-2": ShownCover(id="p-2"),
        },
        tags={"t-1": ShownCover(id="t-1", cover_upload_id="u-1")},
    )
    page = [
        _item(
            LedgerLink(kind="person", id="p-1", name="Ada"),
            LedgerLink(kind="person", id="p-2", name="Bea"),
            LedgerLink(kind="person", id="p-hidden", name="Cai"),
        ),
        _item(
            LedgerLink(kind="person", id="p-gone", name="Esme (since deleted)", gone=True),
            LedgerLink(kind="tag", id="t-1", name="Dusk"),
            LedgerLink(kind="site", id="s-1", name="Lumen"),
        ),
    ]
    first, second = await covered_lines(covers, ME, page)  # type: ignore[arg-type]
    ada, bea, cai = first.detail[0].entries
    gone, dusk, site = second.detail[0].entries
    assert covers.asked == 2
    assert (ada.pictured, ada.cover_asset_id, ada.art) == (
        True,
        "a-9",
        face_version(ME.cache_stamp),
    )
    assert (bea.pictured, bea.cover_asset_id) == (False, None)
    assert cai.pictured is False
    assert (gone.pictured, dusk.pictured, dusk.cover_upload_id) == (None, True, "u-1")
    assert site.pictured is None


async def test_a_page_with_nothing_to_picture_asks_nothing() -> None:
    covers = _Covers(people={}, tags={})
    page = [_item(LedgerLink(kind="site", id="s-1", name="Lumen"))]
    assert await covered_lines(covers, ME, page) == page  # type: ignore[arg-type]
    assert covers.asked == 0


@pytest.fixture
def a_retired_setting(clean_settings_registry: None) -> Iterator[None]:
    registry.register_setting(
        key="lines.now",
        scope="app",
        default=True,
        section="Library",
        label="What answers it now",
        help="A setting a retired key was folded into.",
    )
    registry.retire_setting(
        "lines.before",
        into=("lines.now",),
        read=lambda values: values[0],
        write=lambda value, values: (value,),
        why="a test",
    )
    yield


def test_an_older_default_folder_line_is_called_by_its_row() -> None:
    old = "The download folder for Sites that aren't officially supported"
    assert _setting_label("site_options.*default*.dest_folder_id", old) == "Download folder"
    naming = "The filename template for Sites that aren't officially supported"
    assert _setting_label("site_options.*default*.naming", naming) == naming


@pytest.mark.usefixtures("a_retired_setting")
def test_a_setting_retired_into_another_is_called_by_what_answers_it_now() -> None:
    """Its snapshot is the key or its last label, and neither is what a person can find today."""
    assert _setting_label("lines.before", "Old words") == "What answers it now"
