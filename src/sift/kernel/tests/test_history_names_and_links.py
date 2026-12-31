# SPDX-License-Identifier: AGPL-3.0-or-later
"""A thing's own page names the thing, and each line links the rest: who did it, and from where."""

from __future__ import annotations

import itertools
from collections.abc import Iterator

import pytest

# Imported for their side effect: registering the tables each feature owns.
import sift.slices.download.schema
import sift.slices.faces.schema
import sift.slices.stash_boxes.schema
import sift.slices.suggestions.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.access.catalog.makers import made_by
from sift.kernel.access.history import Actor as By
from sift.kernel.access.history import Event, history_of_asset
from sift.kernel.access.history_members import history_of_collection
from sift.kernel.access.history_person import history_of_person
from sift.kernel.access.sentences_edited import _ran_line
from sift.kernel.access.sentences_pieces import said, text_of
from sift.kernel.access.sentences_retired import retired_words
from sift.kernel.access.sentences_sources import COULD_NOT, MADE_READY
from sift.kernel.access.sentences_who import PRESSED_ACTS
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

PERSON = "01HX0000000000000000000601"
NAME = "Neve Alder"
PUT_AT = 1_700_000_000


async def _named_on(database: Database, files: tuple[str, ...]) -> None:
    """`NAME` on these files by a person's hand, as the link rows say it: no User on any."""
    await database.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (PERSON, NAME)
    )
    for one in files:
        await database.execute(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
            " VALUES (?, ?, NULL, ?)",
            (one, PERSON, PUT_AT),
        )


async def _press(database: Database, user: str, files: tuple[str, ...]) -> None:
    """The act the press records beside its link rows, moved to the rows' moment."""
    async with database.write() as connection:
        act = await record_event(
            connection,
            actor=Actor.user(user),
            verb="linked",
            subject=[Subject(kind="asset", id=one) for one in files],
            object=Object(kind="person", id=PERSON, name=NAME),
        )
    await database.execute(
        "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?", (PUT_AT, act)
    )


def _naming(events: list[Event]) -> Event:
    (one,) = [one for one in events if one.kind == "named"]
    return one


async def test_a_count_of_files_says_which_user_named_the_person(
    temp_db: Database, world: World, actors: Actors
) -> None:
    files = (world.solo, world.twin)
    await _named_on(temp_db, files)
    await _press(temp_db, actors.admin.id, files)

    line = _naming(await history_of_person(temp_db, actors.admin, PERSON))

    assert line.what == f"You named {NAME} on 2 files"
    assert line.actor is By.YOU


async def test_another_user_s_naming_links_the_username_for_an_admin_and_never_tells_a_guest(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    files = (world.solo, world.twin)
    await _named_on(temp_db, files)
    await _press(temp_db, actors.guest.id, files)
    (found,) = await temp_db.fetch_all(
        "SELECT username FROM users WHERE id = ?", (actors.guest.id,)
    )
    username = str(found["username"])

    line = _naming(await history_of_person(temp_db, actors.admin, PERSON))

    assert line.what == f"{username} named {NAME} on 2 files"
    assert (line.pieces[0].kind, line.pieces[0].id) == ("login", actors.guest.id)


@pytest.mark.parametrize("why", ["two users", "fewer files than the count"])
async def test_a_day_no_one_user_accounts_for_names_nobody(
    temp_db: Database, world: World, actors: Actors, why: str
) -> None:
    files = (world.solo, world.twin)
    await _named_on(temp_db, files)
    if why == "two users":
        await _press(temp_db, actors.admin.id, files)
        await _press(temp_db, actors.guest.id, files)
    else:
        await _press(temp_db, actors.admin.id, files[:1])

    line = _naming(await history_of_person(temp_db, actors.admin, PERSON))

    assert line.what == f"{NAME} was named on 2 files"


async def test_a_download_links_the_username_and_the_site_it_came_from(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    username = new_id()
    await temp_db.execute(
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'Harlowquin', 0)",
        (username, world.site),
    )
    await temp_db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, site, site_id, username, asset_id,"
        " created_at, finished_at) VALUES (?, 'https://site.example/1', 'h', 'done', 'site', ?,"
        " 'harlowquin', ?, ?, ?)",
        (new_id(), world.site, world.solo, PUT_AT, PUT_AT + 5),
    )

    (line,) = [
        one
        for one in await history_of_asset(temp_db, access, actors.admin, world.solo)
        if one.kind == "downloaded"
    ]

    assert line.what == "Sift downloaded solo.mp4 from Harlowquin on site"
    assert [(one.kind, one.id) for one in line.pieces if one.kind] == [
        ("asset", world.solo),
        ("username", username),
        ("site", world.site),
    ]


def _old_and_now() -> Iterator[tuple[str, str]]:
    yield "Undo clears the name from every one.", "Undo clears the name from every face."
    yield "Sift learns from it.", "Sift learns from the face."
    yield "Sift learns from them.", "Sift learns from the faces."
    yield "Undo puts Wren Halloway on.", "Undo puts Wren Halloway on."
    yield "3 faces of theirs", "3 faces"
    yield (
        "1 face was asked about when somebody named its group as Wren Halloway, and it looked enough",
        "1 face was asked about when the group was named Wren Halloway, and the face looked enough",
    )
    yield (
        "2 faces were asked about when somebody named their groups as Wren Halloway, and each "
        "looked enough",
        "2 faces were asked about when the groups were named Wren Halloway, and each face "
        "looked enough",
    )
    yield (
        "Sift won't suggest them as duplicates again",
        ("Sift won't suggest the files as duplicates again"),
    )
    yield "The file is still here", "The file is still in your library"
    # A rename and a move of one file.
    yield "Undo gives the file its old name back.", "Undo changes the filename back."
    yield "Undo gives every file its old name back.", "Undo changes every filename back."
    yield (
        "Undo moves the file back to its old folder.",
        "Undo moves the file back to the old folder.",
    )
    # A duplicate the disk kept, and a skipped file brought back.
    yield (
        "Sift couldn't delete clip.mp4, which is still here.",
        "Sift couldn't delete clip.mp4, which is still in your library.",
    )
    yield (
        "The next scan reads the file again, and skips it again if nothing has changed.",
        "The next scan reads the file again, and skips the file again if nothing has changed.",
    )
    yield "The next scan looks at them again.", "The next scan looks at the files again."
    # A username joined to a person.
    yield (
        (
            "The files under this username now belong to this person. Undo removes the "
            "username, its files and the extra name from the person, but keeps the "
            "Person in your library."
        ),
        (
            "The username's files now belong to the Person. Undo removes the username, the username's files and the extra name from the Person, but keeps the Person in your library."
        ),
    )
    # Faces a person or Sift named, and what Undo of each does.
    yield (
        "Sift learns from them. Taking this back takes the name off them, and removes the pictures.",
        "Sift learns from the faces. Undo clears the name from the faces, and removes the pictures.",
    )
    yield (
        "Until now it waited under Needs your input, and Undo puts it back there.",
        "Until now the face waited under Needs your input, and Undo moves the face back there.",
    )
    yield (
        "Undo takes the name off every one, takes them out of the reference pictures and asks you "
        "about them under Needs your input.",
        "Undo clears the name from every face, removes the faces from the reference pictures and "
        "asks you about the faces under Needs your input.",
    )
    yield (
        "The Undo left no picture of Wren Halloway, and 3 questions about them went back to nobody",
        "Sift stopped asking 3 questions about Wren Halloway, because Undo removed the last "
        "reference picture of Wren Halloway",
    )
    yield (
        "Sift added 14 faces it recognized as Wren Halloway to their reference pictures",
        "Sift added 14 faces to the reference pictures of Wren Halloway",
    )
    yield (
        "The face in them is named as another person. Taking this back puts Wren Halloway on them "
        "again.",
        "The face in the files is named as another person. Undo puts Wren Halloway back.",
    )
    yield (
        "It was Confirmed. Taking this back puts the name on it again, as it was, and lets Sift "
        "offer it there in future.",
        "The face was Confirmed. Undo puts the name back and lets Sift suggest the name again.",
    )
    # Details copied between copies, a song's name, a batch of renames, and a Site made a username.
    yield (
        "Carried from pier.mp4, which is identical to it on the fingerprint. Undo puts this file "
        "back as it was and leaves the other copies alone. 2 more were carried with it.",
        "Carried from pier.mp4, which has the same fingerprint as the file. Undo puts the file "
        "back as before and leaves the other copies alone. 2 more were copied too.",
    )
    yield (
        "pier.mp4 carries the same song. Undo takes the name off this file and keeps it off.",
        (
            "pier.mp4 carries the same song. Undo removes the Song's name from the "
            "file, and Sift won't add the name again."
        ),
    )
    yield (
        "Undo puts every one of them back to the name it had.",
        "Undo changes every filename back.",
    )
    yield "Undo puts them all back.", "Undo restores all of these."
    yield "Undo puts the Site back with its files.", "Undo restores the Site with the files."
    yield "Undo asks about it again.", "Undo asks about the Site again."
    yield (
        "All 3 files were kept, and these will not be raised again.",
        "All 3 files were kept, and Sift won't suggest the files as duplicates again.",
    )
    # A task's run, and the settings a benchmark chose.
    yield "Saved library-2026.zip on its schedule.", "Saved library-2026.zip on schedule."
    yield (
        "Sift set scan threads to 8 (it was 4) and face batch to 16 (it was 8)",
        "Sift set scan threads to 8 (4 before) and face batch to 16 (8 before)",
    )
    yield (
        "Sift ran the benchmark by itself when the first library folder was added. Undo puts back "
        "the values each setting had before, where nobody has changed it since.",
        "Sift ran the benchmark because the first library folder was added. Undo puts back "
        "the values each setting had before, unless the setting was changed since.",
    )
    yield (
        "Sift ran the full benchmark by itself the first time it had nothing else to do. Undo puts "
        "back the values each setting had before, where nobody has changed it since.",
        "Sift ran the full benchmark the first time nothing else was running. Undo puts "
        "back the values each setting had before, unless the setting was changed since.",
    )
    yield (
        "Sift measured the storage a new library folder is on, with its other work paused. Undo "
        "puts back the value the setting had before, where nobody has changed it since.",
        "Sift measured the storage a new library folder is on, with other work paused. Undo "
        "puts back the value the setting had before, unless the setting was changed since.",
    )


@pytest.mark.parametrize(("old", "now"), list(_old_and_now()))
def test_a_saved_receipt_reads_in_the_words_sift_says_now(old: str, now: str) -> None:
    assert retired_words(old) == now
    # Reading twice is reading once: a receipt written today passes through untouched.
    assert retired_words(now) == now


def test_a_run_s_stored_note_is_said_in_today_s_words() -> None:
    """A task's note is kept in its run's payload, and its line says the note as it is said now."""
    kept = {"outcome": "done", "seconds": 5, "said": "Saved library-2026.zip on its schedule."}

    line = _ran_line("Sift", said("Automatic backup"), kept)

    assert text_of(line) == (
        "Sift ran Automatic backup in 5 s: Saved library-2026.zip on schedule."
    )


def test_no_two_retired_phrases_undo_each_other() -> None:
    for (_, one), (_, other) in itertools.pairwise(_old_and_now()):
        assert retired_words(f"{one} {other}") == f"{one} {other}"


async def test_created_by_a_user_the_row_does_not_name_is_nobody_s_to_claim(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    """An older row says a user made it and not which: neither reader is told it was them."""
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at, created_by_kind) VALUES (?, ?, 0, 'user')",
        (PERSON, NAME),
    )

    for reader in (actors.admin, actors.guest):
        made = await made_by(temp_db, reader, "person", PERSON)
        assert made is not None
        assert (made.actor, made.user_name) == (By.SOMEBODY, None)


async def test_created_by_names_another_user_to_an_admin_alone(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    """A header's "Created by" says the Username, and a guest reads no User's name."""
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at, created_by_kind, created_by_user_id)"
        " VALUES (?, ?, 0, 'user', ?)",
        (PERSON, NAME, actors.guest.id),
    )
    (found,) = await temp_db.fetch_all(
        "SELECT username FROM users WHERE id = ?", (actors.guest.id,)
    )

    told = await made_by(temp_db, actors.admin, "person", PERSON)
    own = await made_by(temp_db, actors.guest, "person", PERSON)

    assert told is not None and own is not None
    assert (told.actor, told.user_name) == (By.ANOTHER_USER, str(found["username"]))
    assert (own.actor, own.user_name) == (By.YOU, None)


async def test_a_file_with_no_title_or_original_name_is_said_by_its_name_on_disk(
    temp_db: Database, world: World, actors: Actors
) -> None:
    """A shelf's addition line said a blank for a file whose original name was never recorded."""
    await temp_db.execute(
        "UPDATE assets SET title = NULL, original_filename = '' WHERE id = ?", (world.solo,)
    )

    lines = [
        one.what for one in await history_of_collection(temp_db, actors.admin, world.collection)
    ]

    assert any("solo.mp4" in one for one in lines), lines


def test_a_file_s_strip_has_one_name() -> None:
    """The Tasks screen's name for it, in the line of the pass, of a failure and of a press."""
    said = (MADE_READY["sprite"], COULD_NOT["sprites"], PRESSED_ACTS["sprites"][1])

    assert all("scrubber strip" in one for one in said), said
