# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import inspect
import re
from collections.abc import Callable

import pytest

from sift.kernel.access import sentences as say
from sift.kernel.access.history import LINK_KINDS
from sift.kernel.ledger import VERBS
from sift.kernel.tests import sentences_said
from sift.kernel.tests.sentences_said import (
    A_BOX,
    BACKUP,
    COMPUTER,
    DATABASE_FILE,
    ENTITY_PAGE,
    FILE,
    FILE_PAGE,
    FROM_A_BROWSER,
    FROM_LAPTOP,
    PERSON,
    PERSON_PAGE,
    SAID,
    SHELF,
    SITE,
    SOMEBODY,
    TAG,
    USERNAME,
    _feed,
    _page,
)
from sift.kernel.vocabulary import Subject

MACHINE_WORDS = ("record ", "entry", "table", " row", "via ", "database", "attribute")


SCREEN_PHRASES = ("the database file ", "a database file")


MOST_WORDS = 16


VALUES = (SOMEBODY, "poolside", "holiday.mp4", "harlowquin", "Studio", A_BOX, "d")


@pytest.mark.parametrize(("what", "by", "line"), SAID, ids=[one for one, _, _ in SAID])
def test_every_line_is_short_plain_and_unpunctuated(
    what: str, by: str | None, line: say.Line
) -> None:
    words = say.text_of(line)
    assert words, what
    assert not words.endswith("."), what
    assert " -- " not in words, what
    assert "\u2014" not in words, f"{what}: {words}"
    if not any(words.startswith(one) for one in VALUES):
        assert words[0] == words[0].upper(), what
    plain = f" {words.lower()} "
    for phrase in SCREEN_PHRASES:
        plain = plain.replace(phrase, " ")
    for word in MACHINE_WORDS:
        assert word not in plain, what
    assert len(words.split()) <= MOST_WORDS, f"{what}: {words}"


@pytest.mark.parametrize(("what", "by", "line"), SAID, ids=[one for one, _, _ in SAID])
def test_every_line_starts_with_its_actor(what: str, by: str | None, line: say.Line) -> None:
    words = say.text_of(line)
    if by is None:
        assert not words.startswith(("You ", "Sift ", f"{A_BOX} ")), f"{what}: {words}"
        return
    assert words.startswith(f"{by} "), f"{what}: {words}"


def test_pieces_place_each_thing_where_it_sits_and_never_search() -> None:
    line = _feed("linked", subjects=[("asset", FILE)], object_kind="collection", object_piece=SHELF)
    assert say.text_of(line) == "You added holiday.mp4 to d"
    things = [(one.kind, one.text) for one in line if one.kind is not None]
    assert things == [("asset", "holiday.mp4"), ("collection", "d")]


def test_a_face_match_is_one_sentence_on_every_screen() -> None:
    on_a_page = say.text_of(say.recognized_face(PERSON, FILE, [0.75]))
    in_the_feed = say.text_of(
        _feed(
            "linked",
            by="Sift",
            task="faces",
            subjects=[("person", PERSON), ("asset", FILE)],
            object_kind="person",
            object_piece=PERSON,
            sures=[0.75],
        )
    )
    assert on_a_page == in_the_feed == f"Sift recognized {SOMEBODY} in holiday.mp4, 75% sure"
    assert say.matched_sentence(SOMEBODY, "holiday.mp4", [0.75]) == on_a_page


def test_a_folded_list_carries_its_rest_in_one_piece() -> None:
    line = say.listed([(say.thing("tag", str(n), f"t{n}"),) for n in range(9)])
    assert say.text_of(line) == "t0, t1, t2, t3, t4 and 4 more"
    fold = [one for one in line if one.rest]
    assert len(fold) == 1
    assert say.text_of(fold[0].rest) == ", t5, t6, t7 and t8"
    assert say.text_of(say.listed([(say.Piece(f"t{n}"),) for n in range(6)])) == (
        "t0, t1, t2, t3, t4 and t5"
    )


def test_a_folded_song_links_where_it_came_from_and_opens_to_the_files_it_named() -> None:
    source = say.thing("asset", "a2", "longer.mp4")
    folded = say.feed_folded(
        "song_named",
        by="Sift",
        task="fingerprint",
        acts=11,
        object_kind="asset",
        objects=[source],
        subjects=[("asset", FILE), ("asset", say.thing("asset", "a3", "dune.mp4"))],
        subject_counts={"asset": 11},
        payload={"song": "Blue", "source": "shared", "from": "a2"},
    )
    linked = [(one.kind, one.id) for one in folded.pieces if one.kind is not None]
    assert linked == [("asset", "a2")]
    [group] = folded.groups
    assert group.words == "The newest 2 of 11 files"
    assert [one.id for one in group.things] == ["a1", "a3"]


def test_a_line_counting_many_files_says_whose_names_in_the_plural() -> None:
    many = say.thing("files", "p1", "4,000 files")
    one = say.thing("files", "p1", "1 file")
    assert say.text_of(say.filed_under("Sift", SITE, "filename", many, 4181)) == (
        "Sift filed 4,000 files under Studio from filenames"
    )
    assert say.text_of(say.filed_under("Sift", SITE, "filename", one, 1)) == (
        "Sift filed 1 file under Studio from the file's name"
    )
    assert say.text_of(say.put_on("Sift", TAG, "filename", many, 4181)) == (
        "Sift added the Tag poolside to 4,000 files from filenames"
    )
    assert say.from_pass("watermark", 9) == " from a watermark"
    assert say.from_pass(None, 9) == ""


def test_one_plural_rule_says_a_count_and_its_noun() -> None:
    assert say.plural(1, "file", "files") == "1 file"
    assert say.plural(1240, "file", "files") == "1,240 files"
    assert say.plural(3, "person", "people") == "3 people"
    assert say.plural(200_000, "video", "videos", number=lambda n: "about 200,000") == (
        "about 200,000 videos"
    )


def test_a_counted_act_does_not_say_where_twice_when_its_one_subject_is_its_object() -> None:
    box = say.thing("box", "b1", A_BOX)
    line = _feed(
        "asked", by="Sift", count=40, subjects=[("box", box)], object_kind="box", object_piece=box
    )
    assert say.text_of(line) == "Sift asked StashDB about 40 files"


def test_an_entity_edit_names_each_field_by_its_own_word_whatever_order() -> None:
    in_order = _page(
        "edited", ENTITY_PAGE, about_kind="site", payload={"aliases": ["x"], "parent": "y"}
    )
    other_order = _page(
        "edited", ENTITY_PAGE, about_kind="site", payload={"parent": "y", "aliases": ["x"]}
    )
    assert (
        say.text_of(other_order)
        == say.text_of(in_order)
        == "You edited the other names and the parent Site of Studio"
    )


@pytest.mark.parametrize("verb", ["linked", "unlinked"])
def test_a_count_of_faces_is_said_in_faces_and_never_in_files(verb: str) -> None:
    line = _feed(verb, by="Sift", count=344, object_kind="person", object_piece=PERSON)
    assert "344 faces" in say.text_of(line)


def test_the_feed_s_delete_names_the_file_it_ended_and_not_what_it_was_on() -> None:
    line = _feed("deleted", subjects=[("asset", FILE), ("person", PERSON), ("tag", TAG)])
    assert say.text_of(line) == "You deleted the file holiday.mp4"


def test_the_feed_has_a_line_for_every_act_the_kernel_can_record() -> None:
    assert set(say.FEED) == set(VERBS)


def test_every_kind_a_line_can_link_is_one_a_history_knows_how_to_draw() -> None:
    assert set(say.LINKED_KINDS.values()) <= set(LINK_KINDS)


def test_every_kind_has_words_for_its_mark_and_none_says_settled() -> None:
    from sift.kernel.access.history import KINDS

    assert set(KINDS) <= set(say.MEANS)
    assert not [one for one in say.MEANS.values() if "workbench" in one.lower()]
    assert say.means("renamed", actor="you") == "Done by you"
    assert say.means("copied_into", "trim") == "A copy with the ends trimmed"


_NOT_A_LINE = frozenset(
    {
        "pressed_act",
        "times_said",
        "passes_of",
        "over_its_size",
        "may_be_faces",
        "took_back_said",
        "said",
        "text_of",
        "thing",
        "things_in",
        "capitalized",
        "listed",
        "listed_under",
        "many",
        "plural",
        "files",
        "people",
        "tags",
        "usernames",
        "faces",
        "counted_faces",
        "and_then",
        "files_of_username",
        "username_opens",
        "files_in_folder",
        "folder_named",
        "download_row",
        "faces_of_person",
        "the_faces",
        "by_word",
        "from_pass",
        "from_maker",
        "ends_its_thing",
        "with_its_kind",
        "failures_in",
        "names_before",
        "undid_answers",
        "filled_field",
        "filled_fields",
        "filled_in_fold",
        "since_removed",
        "brought_named",
        "sift_from",
        "today_words",
        "moved_into",
        "folder_of",
        "how_sure",
        "copy_verb",
        "matched_sentence",
        "carried_sentence",
        "filled_folded",
        "name_of",
        "mention",
        "edited_folded",
        "cover_changed",
        "brought_over",
        "counted_line",
        "payload_of",
        "fields_of",
        "deleted_where",
        "subject_line_of",
        "learning_run",
        "means",
        "download_failed",
        "failure_today",
        "times",
        "setting_changed",
        "merged_line",
        "as_then",
        "deleted_on",
        "download_line",
        "failed_because",
        "processed_steps",
        "open_on",
        "since_deleted",
        "number_changed",
    }
)


def test_a_username_number_changed_says_the_old_value_and_a_first_one_says_only_the_new() -> None:
    assert say.number_changed(
        {"number_site": "Instagram", "number_before": "4242", "number_after": "12345678"}
    ) == ("changed the Instagram ID", " from 4242 to 12345678")
    assert say.number_changed({"number_site": "Instagram", "number_after": "4242"}) == (
        "set the Instagram ID",
        " to 4242",
    )
    assert say.number_changed({"fields": ["name"]}) is None


def test_every_builder_is_in_the_table() -> None:
    source = inspect.getsource(sentences_said)
    table = source[source.index("SAID: tuple") :]
    called = set(re.findall(r"say\.(\w+)\(", table)) | {"event_said", "feed_line"}
    builders = {
        name
        for name, value in vars(say).items()
        if isinstance(value, Callable)  # type: ignore[arg-type]
        and inspect.isfunction(value)
        and value.__module__.startswith(say.__name__)
        and not name.startswith("_")
    }
    assert builders - _NOT_A_LINE - called == set()


@pytest.mark.parametrize(
    ("line", "said"),
    [
        (
            _page(
                "song_named",
                FILE_PAGE,
                by="Sift",
                object_kind="site",
                object_id="s",
                object_name="PMVHaven",
                payload={"song": "Blue"},
            ),
            "Sift named the Song Blue on holiday.mp4 from PMVHaven's page",
        ),
        (
            _page(
                "song_named",
                ENTITY_PAGE,
                by="Sift",
                object_kind="site",
                object_id="s",
                object_name="PMVHaven",
                from_object=True,
                subjects=[Subject(kind="asset", id="a", name="x.mp4")],
                payload={"song": "Blue"},
            ),
            "Sift named the Song Blue on x.mp4 from PMVHaven's page",
        ),
        (
            _page(
                "song_named", FILE_PAGE, by="Sift", payload={"song": "Blue", "source": "acoustid"}
            ),
            "Sift named the Song Blue on holiday.mp4 from AcoustID",
        ),
        (
            _page(
                "song_named",
                FILE_PAGE,
                by="Sift",
                object_kind="asset",
                object_id="b",
                object_name="y.mp4",
                payload={"song": "Blue", "source": "shared", "from": "b"},
            ),
            "Sift named the Song Blue on holiday.mp4, from the same music as y.mp4",
        ),
        (
            _page(
                "song_named",
                FILE_PAGE,
                by="Sift",
                object_kind="asset",
                object_id="b",
                object_name="y.mp4",
                from_object=True,
                subjects=[Subject(kind="asset", id="a", name="x.mp4")],
                payload={"song": "Blue", "source": "shared", "from": "b"},
            ),
            "Sift named the Song Blue on x.mp4, from the same music as y.mp4",
        ),
        (
            _feed(
                "song_named",
                by="Sift",
                subjects=[("asset", FILE)],
                payload={"song": "Blue", "source": "acoustid"},
            ),
            "Sift named the Song Blue on holiday.mp4 from AcoustID",
        ),
        (
            _feed(
                "song_named",
                by="Sift",
                subjects=[("asset", FILE)],
                object_kind="asset",
                object_piece=say.thing("asset", "a2", "longer.mp4"),
                payload={"song": "Blue", "source": "shared", "from": "a2"},
            ),
            "Sift named the Song Blue on holiday.mp4, from the same music as longer.mp4",
        ),
        (
            say.feed_folded(
                "song_named",
                by="Sift",
                task="fingerprint",
                acts=11,
                object_kind="asset",
                objects=[say.thing("asset", "a2", "longer.mp4")],
                subjects=[("asset", FILE)],
                subject_counts={"asset": 11},
                payload={"song": "Blue", "source": "shared", "from": "a2"},
            ).pieces,
            "Sift named the Song Blue on 11 files, from the same music as longer.mp4",
        ),
        (
            say.feed_folded(
                "song_named",
                by="Sift",
                task="music_lookup",
                acts=2,
                subjects=[("asset", FILE)],
                subject_counts={"asset": 2},
                payload={"song": "Blue", "source": "acoustid"},
            ).pieces,
            "Sift named the Song Blue on 2 files from AcoustID",
        ),
        (
            say.feed_folded(
                "song_named",
                by="Sift",
                task="download",
                acts=3,
                object_kind="site",
                objects=[SITE],
                subjects=[("asset", FILE)],
                subject_counts={"asset": 3},
                payload={"song": "Blue"},
            ).pieces,
            "Sift named the Song Blue on 3 files from Studio's page",
        ),
        (
            say.undone(say.said("Sift named the Song Blue on ", FILE)),
            "Undone: Sift named the Song Blue on holiday.mp4",
        ),
        (
            _feed("decided", title="Chose to fingerprint the music later"),
            "Chose to fingerprint the music later",
        ),
        (
            _feed(
                "added",
                by="Sift",
                task="watermark",
                subjects=[("username", USERNAME)],
                object_kind="site",
                object_piece=SITE,
            ),
            "Sift added the username harlowquin to Studio from a watermark",
        ),
        (say.shared_with("You", "fff", FILE), "You shared holiday.mp4 with guest fff"),
        (
            say.shared_with(None, "fff", say.with_its_kind("tag", TAG), share=False),
            "The Tag poolside was kept private from guest fff",
        ),
        (
            say.asked_and_found_nothing(A_BOX, FILE),
            "Sift asked StashDB about holiday.mp4 and nothing matched",
        ),
        (
            say.person_added("Sift", PERSON, "folder"),
            f"Sift added {SOMEBODY} to the library from a folder name",
        ),
        (
            say.kept_mine(None, PERSON, A_BOX, "breast type"),
            "Neve Alder's breast type was kept over StashDB's answer",
        ),
        (_page("kept_local", PERSON_PAGE), "You turned off stash-box lookups for Neve Alder"),
        (_page("revealed", FILE_PAGE), "You unhid holiday.mp4"),
    ],
)
def test_the_verify_rows_read_exactly(line: say.Line, said: str) -> None:
    assert say.text_of(line) == said


def _on_its_page(verb: str, kind: str, name: str, file: str = "holiday.mp4") -> say.Line:
    return _page(
        verb,
        ENTITY_PAGE,
        object_kind=kind,
        object_id="o",
        object_name=name,
        from_object=True,
        subjects=[Subject(kind="asset", id="a", name=file)],
    )


REWRITTEN: tuple[tuple[str, say.Line, str], ...] = (
    (
        "a face match on their page",
        say.recognized_face(PERSON, say.thing("asset", "a", "image.png"), [0.76]),
        "Sift recognized Neve Alder in image.png, 76% sure",
    ),
    (
        "a face chosen as their cover",
        _page(
            "edited",
            PERSON_PAGE,
            by="Sift",
            task="faces",
            object_kind="asset",
            object_id="a",
            object_name="image.png",
        ),
        "Sift chose Neve Alder's face in image.png as the cover",
    ),
    (
        "a file chosen as their cover",
        _page(
            "edited", PERSON_PAGE, object_kind="asset", object_id="a", object_name="a1b2c3d4.jpg"
        ),
        "You chose a1b2c3d4.jpg as Neve Alder's cover",
    ),
    (
        "this file chosen as somebody's cover",
        _page(
            "edited",
            FILE_PAGE,
            object_kind="asset",
            object_id="a",
            object_name="x",
            from_object=True,
            subjects=[Subject(kind="person", id="p", name=SOMEBODY)],
        ),
        f"You chose x as {SOMEBODY}'s cover",
    ),
    (
        "a picture chosen as a Photo Set's cover, in the feed",
        _feed(
            "edited",
            by="Sift",
            subjects=[("photo_set", say.thing("photo_set", "s", "Cassia Lynn"))],
            object_kind="asset",
            object_piece=say.thing("asset", "a", "beach.jpg"),
        ),
        "Sift chose beach.jpg as the cover of the Photo Set Cassia Lynn",
    ),
    (
        "this file chosen as a Photo Set's cover",
        _page(
            "edited",
            FILE_PAGE,
            object_kind="asset",
            object_id="a",
            object_name="x",
            from_object=True,
            subjects=[Subject(kind="photo_set", id="s", name="Cassia Lynn")],
        ),
        "You chose x as the cover of the Photo Set Cassia Lynn",
    ),
    (
        "a file added to a Collection",
        _on_its_page("linked", "collection", "d", "1600000000000.jpg"),
        "You added 1600000000000.jpg to d",
    ),
    (
        "a file removed from a Collection",
        _on_its_page("unlinked", "collection", "d", "clip_12-34.jpg"),
        "You removed clip_12-34.jpg from d",
    ),
    (
        "a tag removed, on the tag's page",
        _on_its_page("unlinked", "tag", "poolside", "0f1e2d3c.mp4"),
        "You removed the Tag poolside from 0f1e2d3c.mp4",
    ),
    (
        "downloaded",
        _page(
            "downloaded",
            FILE_PAGE,
            by="Sift",
            object_kind="site",
            object_id="s",
            object_name="Studio",
        ),
        "Sift downloaded holiday.mp4 from Studio",
    ),
    (
        "a watermark filing in the feed",
        _feed(
            "linked",
            by="Sift",
            task="watermark",
            subjects=[("asset", say.thing("asset", "a", "5e6f7a8b.jpg"))],
            object_kind="site",
            object_piece=SITE,
        ),
        "Sift filed 5e6f7a8b.jpg under Studio from a watermark",
    ),
    (
        "a Photo Set under the floor",
        _feed(
            "deleted",
            by="Sift",
            task="photo_set_floor",
            subjects=[("photo_set", say.thing("photo_set", "ps", "poolside"))],
            payload={"under_floor": 10},
        ),
        "Sift deleted the Photo Set poolside for having fewer than 10 photos",
    ),
    (
        "a download refused, and why",
        _page(
            "download_failed",
            FILE_PAGE,
            by="Sift",
            object_kind="site",
            object_id="s",
            object_name="Studio",
            payload={"code": "http-410"},
        ),
        "Sift couldn't download holiday.mp4 from Studio because the Site answered 410 Gone",
    ),
    (
        "a download Sift cannot make yet",
        _page(
            "download_failed",
            ENTITY_PAGE,
            by="Sift",
            object_kind="site",
            object_id="s",
            object_name="Studio",
            from_object=True,
            payload={"code": "unsupported"},
        ),
        "Sift couldn't finish a download from Studio because Sift doesn't support the Site yet",
    ),
    (
        "lookups turned off",
        _feed("kept_local", subjects=[("person", PERSON)]),
        f"You turned off stash-box lookups for {SOMEBODY}",
    ),
    (
        "a file of theirs deleted",
        _page(
            "deleted",
            ENTITY_PAGE,
            about_kind="person",
            subjects=[Subject(kind="asset", id="a", name="9a8b7c6d.jpg")],
            payload={"from": "disk"},
        ),
        "You deleted 9a8b7c6d.jpg, which Neve Alder was in, from the disk",
    ),
    (
        "a file with this tag deleted",
        _page(
            "deleted",
            ENTITY_PAGE,
            about_kind="tag",
            subjects=[Subject(kind="asset", id="a", name="9a8b7c6d.jpg")],
            payload={"from": "sift"},
        ),
        "You deleted 9a8b7c6d.jpg, which had the Tag poolside, from Sift only",
    ),
    (
        "shared with a guest",
        _feed(
            "shared",
            subjects=[("asset", FILE)],
            object_kind="login",
            object_piece=say.Piece("fff"),
        ),
        "You shared holiday.mp4 with guest fff",
    ),
    (
        "kept private from a guest",
        say.shared_with(None, "fff", say.with_its_kind("tag", TAG), share=False),
        "The Tag poolside was kept private from guest fff",
    ),
    (
        "a watermark filing undone",
        say.watermark_refused(FILE),
        "The filing from the watermark on holiday.mp4 was permanently undone",
    ),
    (
        "face data deleted",
        _feed("forgot", subjects=[("setting", say.Piece("Faces"))], count=1203),
        "You deleted everything in Faces and the names added to 1,203 files",
    ),
    ("a save to your device", _page("saved", FILE_PAGE), "You saved holiday.mp4 to your device"),
    (
        "fingerprints",
        _page("scanned", FILE_PAGE, by="Sift"),
        "Sift generated fingerprints for holiday.mp4",
    ),
    (
        "fingerprints that came back empty",
        _page("scanned", FILE_PAGE, by="Sift", payload={"empty": True}),
        "Sift found nothing to fingerprint in holiday.mp4",
    ),
    (
        "fingerprints that came back empty, in the feed",
        _feed("scanned", by="Sift", subjects=[("asset", FILE)], payload={"empty": True}),
        "Sift found nothing to fingerprint in holiday.mp4",
    ),
    ("faces removed", say.faces_taken_off(FILE, 3), "3 faces were removed from holiday.mp4"),
    (
        "a task ran, with its counts",
        _feed(
            "ran",
            by="Sift",
            subjects=[("run", say.Piece("Scan"))],
            payload={"seconds": 42, "files": 1203, "jobs_failed": 3, "stopped": False},
        ),
        "Sift ran Scan in 42 s: 1,203 files, 3 failed",
    ),
    (
        "a scan ran, with how many files were new",
        _feed(
            "ran",
            by="Sift",
            subjects=[("run", say.Piece("Scan"))],
            payload={"seconds": 42, "files": 1203, "new": 12, "jobs_failed": 0},
        ),
        "Sift ran Scan in 42 s: 1,203 files, 12 new",
    ),
    (
        "a scan ran and found nothing new",
        _feed(
            "ran",
            by="Sift",
            subjects=[("run", say.Piece("Scan"))],
            payload={"seconds": 42, "files": 1203, "new": 0},
        ),
        "Sift ran Scan in 42 s: 1,203 files, none new",
    ),
    (
        "a task you ran that ended early",
        _feed(
            "ran",
            subjects=[("run", say.Piece("Identify"))],
            payload={"seconds": 3900, "files": 300, "jobs_failed": 0, "stopped": True},
        ),
        "You ran Identify for 1 h 5 min, which ended early: 300 files",
    ),
    (
        "a task Sift was closed on",
        _feed(
            "ran",
            subjects=[("run", say.Piece("Identify"))],
            payload={"seconds": 3900, "files": 300, "stopped": False, "interrupted": True},
        ),
        "You ran Identify for 1 h 5 min, until Sift was closed: 300 files",
    ),
    (
        "a dry run, with what it said",
        _feed(
            "ran",
            subjects=[("run", say.Piece("Dry run"))],
            payload={
                "seconds": 3,
                "outcome": "done",
                "said": '{"dry": 1, "said": "Look up new files on stash-boxes would ask StashDB about 40 files. '
                'Nothing was changed.", "parts": [], "names": [], "more": 0, "cannot": []}',
            },
        ),
        "You did a dry run in 3 s: Look up new files on stash-boxes would ask StashDB about 40 files. "
        "Nothing was changed.",
    ),
    (
        "a dry run says its headline, never its list of files",
        _feed(
            "ran",
            subjects=[("run", say.Piece("Dry run"))],
            payload={
                "seconds": 3,
                "outcome": "done",
                "said": '{"dry": 1, "said": "Look up new files on stash-boxes would ask StashDB about 40 files. '
                'First files: beach.jpg, dunes.jpg. Nothing was changed.", "head": "Look up new '
                'files on stash-boxes would ask StashDB about 40 files.", "parts": [], '
                '"names": ["beach.jpg"], '
                '"more": 0, "cannot": []}',
            },
        ),
        "You did a dry run in 3 s: Look up new files on stash-boxes would ask StashDB about 40 files.",
    ),
    (
        "a task's finished run says what it did, in its own sentence",
        _feed(
            "ran",
            by="Sift",
            subjects=[("run", say.Piece("Delete unplayed copies"))],
            payload={
                "task": "unplayed-copies",
                "outcome": "done",
                "seconds": 0,
                "said": "Deleted 50 copies that nobody played for 7 days.",
            },
        ),
        "Sift ran Delete unplayed copies in 0 s: Deleted 50 copies that nobody played for 7 days.",
    ),
    (
        "a task's run that failed says so, and never reads as one that finished",
        _feed(
            "ran",
            by="Sift",
            subjects=[("run", say.Piece("Automatic backup"))],
            payload={"task": "backup", "outcome": "failed", "seconds": 5, "said": "disk I/O error"},
        ),
        "Sift ran Automatic backup for 5 s, which failed",
    ),
    (
        "a task's run somebody canceled ended early",
        _feed(
            "ran",
            subjects=[("run", say.Piece("Automatic backup"))],
            payload={"task": "backup", "outcome": "canceled", "seconds": 5, "said": None},
        ),
        "You ran Automatic backup for 5 s, which ended early",
    ),
    (
        "a run whose note is only a sentence",
        _feed(
            "ran",
            subjects=[("run", say.Piece("Dry run"))],
            payload={"seconds": 3, "said": "{not a report"},
        ),
        "You ran Dry run in 3 s",
    ),
    (
        "a box's answer, the details it filled",
        _feed(
            "enriched",
            by=A_BOX,
            subjects=[("person", PERSON)],
            object_kind="box",
            object_piece=say.Piece(A_BOX),
            payload={"birth_date": 1, "height_cm": 1},
        ),
        f"StashDB filled in {SOMEBODY}'s birthdate and height",
    ),
    (
        "a box's answer you applied, counted",
        _feed(
            "enriched",
            subjects=[("person", PERSON)],
            object_kind="box",
            object_piece=say.Piece(A_BOX),
            payload={one: 1 for one in ("birth_date", "height_cm", "country", "gender")},
        ),
        f"You filled in 4 of {SOMEBODY}'s details from StashDB",
    ),
    (
        "a box's answer whose details were stored as a list",
        _feed(
            "enriched",
            by=A_BOX,
            subjects=[("person", PERSON)],
            object_kind="box",
            object_piece=say.Piece(A_BOX),
            payload=say.payload_of('["birth_date", "height_cm"]'),
        ),
        f"StashDB filled in {SOMEBODY}'s birthdate and height",
    ),
)


@pytest.mark.parametrize(
    ("line", "said"),
    [(line, said) for _, line, said in REWRITTEN],
    ids=[what for what, _, _ in REWRITTEN],
)
def test_the_rewritten_lines_read_exactly(line: say.Line, said: str) -> None:
    assert say.text_of(line) == said


def test_a_recolour_an_older_build_recorded_still_reads() -> None:
    line = say._edited_line(
        "You",
        subjects=say.said("outdoors"),
        object_line=(),
        object_kind=None,
        fields=["color"],
        fields_kind="tag",
        payload={},
    )
    assert line.what == "You edited the color of outdoors"


@pytest.mark.parametrize(
    ("verb", "subject", "said"),
    [
        (
            "restored",
            ("backup", BACKUP),
            "Sift restored the library from the backup from 14 November 2023",
        ),
        (
            "adopted",
            ("database_file", DATABASE_FILE),
            "Sift created the library from the database file old-library.sqlite3",
        ),
    ],
    ids=["a backup", "a database file"],
)
def test_a_library_says_where_it_came_from(
    verb: str, subject: tuple[str, say.Piece], said: str
) -> None:
    assert say.text_of(_feed(verb, by=say.SIFT, subjects=[subject])) == said


@pytest.mark.parametrize(
    ("verb", "payload", "said"),
    [
        (
            "sharing_turned_on",
            FROM_LAPTOP,
            "You turned on network sharing on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "sharing_turned_off",
            FROM_A_BROWSER,
            "You turned off network sharing on DESK-ONE, from another computer",
        ),
        (
            "start_with_windows_on",
            FROM_LAPTOP,
            "You set Sift to start with Windows on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "start_with_windows_off",
            FROM_LAPTOP,
            "You stopped Sift starting with Windows on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "firewall_opened",
            FROM_LAPTOP,
            "You opened the firewall port for Sift on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "storage_moved",
            FROM_LAPTOP,
            "You moved Sift data to another folder on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "update_started",
            {**FROM_LAPTOP, "version": "0.1.300"},
            "You started installing Sift 0.1.300 on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "update_started",
            FROM_LAPTOP,
            "You started installing a newer Sift on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "library_opened",
            {**FROM_LAPTOP, "library": "Holidays"},
            "You opened the library Holidays on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "library_opened",
            {**FROM_LAPTOP, "library": "{by}"},
            "You opened another library on DESK-ONE, from LAPTOP-TWO",
        ),
        (
            "restarted",
            {"here": True},
            "You restarted Sift on DESK-ONE, from the computer's own screen",
        ),
        (
            "restarted",
            {"from": "{subjects}"},
            "You restarted Sift on DESK-ONE, from another computer",
        ),
    ],
)
def test_an_act_on_the_computer_running_sift_says_who_what_where_and_from_which_device(
    verb: str, payload: dict[str, object], said: str
) -> None:
    assert say.text_of(_feed(verb, subjects=[("computer", COMPUTER)], payload=payload)) == said
    folded = say.feed_folded(
        verb, by=say.YOU, acts=2, subjects=[("computer", COMPUTER)], payload=payload
    )
    assert say.text_of(folded.pieces) == said
