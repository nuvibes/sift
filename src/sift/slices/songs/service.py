# SPDX-License-Identifier: AGPL-3.0-or-later
"""Song writes, and the reads those writes check themselves against.

The Photo Sets slice's three rules, for the same reasons (see `slices/photo_sets/service.py`):
nothing here decides who may do anything (the route resolves the song through the access layer
first), every write records what it did in the ledger, and a write that changes what a screen
draws says so.

**A file's song is the kernel's.** Which song a file carries is a row of `song_files`, written
only through the kernel's song door (`kernel/content/songs.py`), so a file put on a song or taken
off it here goes through that door like Sift's own writers do; and the file's Music field, which
the record, the search index and the `music:` filter read, follows the song by the database's own
triggers. So a rename here renames every file's field, a merge moves every file's field to the
survivor's name, and a delete empties them: the reply says which files those were, for the route
to tell the search index.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sift.kernel.access import ObjectType, Viewer, gone_from_hidden, visibility_hiding
from sift.kernel.access.stamps import bump_stamps_for_object
from sift.kernel.audience import EVERY_ADMIN, EVERY_VIEW, Audience
from sift.kernel.changes import About, announce, telling, who_may_see_this_thing, whoever_sees
from sift.kernel.content import songs
from sift.kernel.content.entity_state import opinion_before
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.covers import ChosenCover, chosen_from_row, cover_change
from sift.kernel.db import Connection, Database, in_clause
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.ledger import ACTOR_USER, Actor, Object, record_event, record_press
from sift.kernel.sorting import sort_key
from sift.kernel.vocabulary import Subject
from sift.kernel.wiring import Part

#: Files the first write of an add or a removal carries; later writes are sized by `PagePacer`.
PAGE_FIRST = PRESS_FIRST_PAGE
PAGE_MOST = PRESS_MOST_PAGE

_ONE = "SELECT id, name, recording_id, notes FROM songs WHERE id = ?"
_RENAME = "UPDATE songs SET name = ?, name_sort = ? WHERE id = ? RETURNING id"
_SET_NOTES = "UPDATE songs SET notes = ? WHERE id = ? RETURNING id"
_CHOSEN_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM songs WHERE id = ?"
)
#: One statement writes every cover pointer. See `photo_sets.service._SET_COVER`.
_SET_COVER = (
    "UPDATE songs SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL WHERE id = ? RETURNING name"
)
_DELETE = "DELETE FROM songs WHERE id = ?"
#: The files carrying one song, which a rename, a merge and a delete change the field of.
_FILES_OF = "SELECT asset_id FROM song_files WHERE song_id = ? ORDER BY asset_id"
_FILES_OF_MANY = "SELECT asset_id FROM song_files WHERE song_id IN (?*) ORDER BY asset_id"
_NAMES_OF = "SELECT id, name, recording_id, notes FROM songs WHERE id IN (?*)"
#: A merge: every file of the songs going moves to the one kept, and the field follows (the
#: `song_music_moved` trigger in the kernel's door).
_MOVE_FILES = "UPDATE song_files SET song_id = ? WHERE song_id IN (?*)"
#: The survivor takes what it has not got: the recording that says which piece of music it is, and
#: the note somebody wrote. Its own name and cover stay, which is what keeping it means.
_TAKE_RECORDING = "UPDATE songs SET recording_id = ? WHERE id = ? AND recording_id IS NULL"
_LET_GO_OF_RECORDING = "UPDATE songs SET recording_id = NULL WHERE id = ?"
_TAKE_NOTES = "UPDATE songs SET notes = ? WHERE id = ? AND (notes IS NULL OR notes = '')"
_DELETE_MANY = "DELETE FROM songs WHERE id IN (?*)"

_SET_FAVORITE = """
INSERT INTO song_user_state (song_id, user_id, favorite, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(song_id, user_id) DO UPDATE SET
  favorite = excluded.favorite, updated_at = excluded.updated_at
RETURNING favorite, rating
"""
_SET_VAULT = """
INSERT INTO song_user_state (song_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(song_id, user_id) DO UPDATE SET
  hidden = excluded.hidden, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
"""

_SET_RATING = """
INSERT INTO song_user_state (song_id, user_id, rating, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(song_id, user_id) DO UPDATE SET
  rating = excluded.rating, updated_at = excluded.updated_at
RETURNING favorite, rating
"""


@dataclass(frozen=True, slots=True)
class Song:
    """A song as the table holds it, unscoped. What a screen is shown is `SongView`."""

    id: str
    name: str
    recording_id: str | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class Changed:
    """What a write changed: whether it landed, and the files whose Music field moved with it,
    which the route hands to the search index (a song's name is in each file's words)."""

    done: bool
    files: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Credited:
    """What setting a song's artists left: whether the song was there, and its credits after."""

    done: bool
    artists: tuple[songs.Credit, ...] = ()


@dataclass(frozen=True, slots=True)
class Merged:
    """What a merge of songs moved, or would move. See `models.SongsMerged`."""

    into_name: str
    from_names: tuple[str, ...]
    files: tuple[str, ...]


def _song_of(row) -> Song:  # type: ignore[no-untyped-def]
    return Song(
        id=str(row["id"]),
        name=str(row["name"]),
        recording_id=row["recording_id"],
        notes=row["notes"],
    )


async def song_in(connection: Connection, song_id: str) -> Song | None:
    """One song's row, read inside the caller's write."""
    rows = list(await connection.execute_fetchall(_ONE, (song_id,)))
    return _song_of(rows[0]) if rows else None


def _opinion_of(row) -> tuple[bool, int | None]:  # type: ignore[no-untyped-def]
    return bool(row["favorite"]), None if row["rating"] is None else int(row["rating"])


async def _credit_from_first(connection: Connection, into: str, gone: Sequence[Song]) -> None:
    """Credit `into` with the artists of the first song going that credits any."""
    for one in gone:
        credited = await songs.credits_of(connection, one.id)
        if credited:
            await songs.credit(
                connection,
                into,
                [artist.name for artist in credited],
                made=songs.UNSAID,
                source=None,
            )
            break


class SongService:
    """Song writes. The kernel's door writes a file's song; this writes the song's own row."""

    def __init__(self, database: Database, *, clock: Callable[[], float] = time.time) -> None:
        self._db = database
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    async def get(self, song_id: str) -> Song | None:
        """One song's row, unscoped. The route has resolved it against the viewer first."""
        row = await self._db.fetch_one(_ONE, (song_id,))
        return None if row is None else _song_of(row)

    async def create(
        self,
        name: str,
        *,
        by_user: str,
        shown: Callable[[str], Awaitable[bool]] | None = None,
    ) -> Song:
        """The song a name means, made by this user where no song is called that.

        A song's identity is its recording where AcoustID said one and its name where nothing did
        (`kernel/content/songs.py`), so making one by a name a song already carries answers THAT
        song rather than a second of the same name: the two would be one piece of music twice, and
        the Music page would hold a merge waiting to happen. A song `shown` refuses is passed over:
        to somebody who may not be shown it the name is free, and any other answer says it is there.
        """
        besides = [] if shown is None else await self._not_shown(name, shown)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            song_id = await songs.song_called(
                connection, name, made=songs.by_user(by_user), besides=besides
            )
        if song_id is None:  # pragma: no cover (the model refuses a blank name)
            raise ValueError("a song's name cannot be blank")
        made = await self.get(song_id)
        if made is None:  # pragma: no cover (written a moment ago)
            raise ValueError("the song was not written")
        return made

    async def _not_shown(self, name: str, shown: Callable[[str], Awaitable[bool]]) -> list[str]:
        """The songs of this name that `shown` refuses."""
        rows = await self._db.fetch_all(songs.SONGS_CALLED, (songs.cleaned_song(name),))
        return [str(row["id"]) for row in rows if not await shown(str(row["id"]))]

    async def files_of(self, song_id: str) -> list[str]:
        """The files carrying one song, unscoped: for the search index, never for a screen."""
        return [str(row["asset_id"]) for row in await self._db.fetch_all(_FILES_OF, (song_id,))]

    async def rename(self, song_id: str, name: str, *, actor: Actor) -> Changed:
        """Rename the song, and with it the Music field of every file carrying it (the kernel's
        trigger). The name it had goes into the event, because the column is overwritten in place.
        """
        was = await self.get(song_id)
        if was is None:
            return Changed(done=False)
        cleaned = songs.cleaned_song(name)
        if cleaned == was.name:
            return Changed(done=True)
        files = await self.files_of(song_id)
        async with telling(self._db, whoever_sees("song", song_id), About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(_RENAME, (cleaned, sort_key(cleaned), song_id))
            )
            if not rows:  # pragma: no cover (resolved a moment ago)
                return Changed(done=False)
            await record_event(
                connection,
                actor=actor,
                verb="renamed",
                subject=Subject(kind="song", id=song_id, name=cleaned),
                payload=json.dumps({"before": was.name}),
            )
            if files:
                announce(await who_may_see_this_thing(connection, "song", song_id), About.LIBRARY)
        return Changed(done=True, files=tuple(files))

    async def set_notes(self, song_id: str, notes: str | None, *, actor: Actor) -> bool:
        """Write the note somebody typed on it. False when there is no such song."""
        was = await self.get(song_id)
        if was is None:
            return False
        async with telling(self._db, whoever_sees("song", song_id), About.LIBRARY) as connection:
            rows = list(await connection.execute_fetchall(_SET_NOTES, (notes, song_id)))
            if rows:  # pragma: no branch (resolved a moment ago)
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="song", id=song_id, name=was.name),
                    payload=json.dumps({"field": "notes"}),
                )
        return bool(rows)

    async def chosen_cover(self, song_id: str) -> ChosenCover:
        """What this song is drawn as: an uploaded picture, a file and a moment of it, or nothing
        (the music glyph)."""
        row = await self._db.fetch_one(_CHOSEN_COVER, (song_id,))
        if row is None:  # pragma: no cover (the route resolved the song a line ago)
            return ChosenCover()
        return chosen_from_row(row)

    async def set_cover(
        self,
        song_id: str,
        asset_id: str | None,
        at_ms: int | None = None,
        upload_id: str | None = None,
        *,
        actor: Actor,
        frame: CoverFrame | None = None,
    ) -> bool:
        """Choose the picture the song is drawn as. See `PhotoSetService.set_cover`."""
        async with telling(self._db, whoever_sees("song", song_id), About.LIBRARY) as connection:
            was = list(await connection.execute_fetchall(_CHOSEN_COVER, (song_id,)))
            change = cover_change(
                chosen_from_row(was[0]) if was else ChosenCover(),
                asset_id=asset_id,
                at_ms=at_ms,
                upload_id=upload_id,
                frame=frame,
                box=None,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_COVER,
                    (asset_id, at_ms, upload_id, change.frame, change.cleared_at, song_id),
                )
            )
            if rows:
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="song", id=song_id, name=str(rows[0]["name"])),
                    object=change.object,
                    payload=change.payload,
                )
        return bool(rows)

    async def delete(self, song_id: str, *, actor: Actor) -> Changed:
        """Delete the song. Its files stay, keep their music fingerprints and lose the name: the
        cascade takes each file's row off it, and the kernel's trigger empties each Music field.
        """
        was = await self.get(song_id)
        if was is None:
            return Changed(done=False)
        async with telling(self._db, whoever_sees("song", song_id), About.LIBRARY) as connection:
            # Every file taken off it by hand, so no pass names the song on them again.
            await gone_from_hidden.keep(connection, "song", song_id)
            files = await songs.let_go_of(connection, song_id)
            cursor = await connection.execute(_DELETE, (song_id,))
            if not cursor.rowcount:  # pragma: no cover (resolved a moment ago)
                return Changed(done=False)
            # Its credits went with it (the cascade); an artist nothing else credits goes too.
            await songs.forget_uncredited_artists(connection)
            await record_event(
                connection,
                actor=actor,
                verb="deleted",
                subject=Subject(kind="song", id=song_id, name=was.name),
                payload=json.dumps({"files": len(files)}),
            )
            if files:
                announce(await who_may_see_this_thing(connection, "song", song_id), About.LIBRARY)
        return Changed(done=True, files=tuple(files))

    async def add(
        self,
        song_id: str,
        asset_ids: Sequence[str],
        *,
        actor: Actor,
        acts: dict[str, str] | None = None,
    ) -> list[str]:
        """Put files on the song by hand, in the order given. The files that moved. `acts`, the one
        act of the press, is kept by a caller whose press is several calls.

        A file on another song moves to this one, as choosing this song in its Music field would
        move it: a file carries one song. A file already on it is left as it was and not counted.
        """
        was = await self.get(song_id)
        if was is None:
            return []
        step = songs.put_on_by_hand
        return await _paced(was, asset_ids, step, "linked", self._db, actor, acts)

    async def remove(
        self,
        song_id: str,
        asset_ids: Sequence[str],
        *,
        actor: Actor,
        acts: dict[str, str] | None = None,
    ) -> list[str]:
        """Take files off the song. The files that were on it; `acts` as `add` takes it."""
        was = await self.get(song_id)
        if was is None:
            return []
        return await _paced(was, asset_ids, songs.take_off, "unlinked", self._db, actor, acts)

    async def merging(self, into: str, going: Sequence[str]) -> tuple[Song, list[Song]] | None:
        """The survivor and the songs going, read before anything moves. None where any is gone."""
        sql, values = in_clause(_NAMES_OF, [into, *going])
        rows = {str(row["id"]): row for row in await self._db.fetch_all(sql, values)}
        if into not in rows or any(one not in rows for one in going):
            return None
        return _song_of(rows[into]), [_song_of(rows[one]) for one in going]

    async def weigh_merge(self, into: str, going: Sequence[str]) -> Merged | None:
        """What folding these songs into one would move. Nothing is written."""
        found = await self.merging(into, going)
        if found is None:
            return None
        kept, gone = found
        sql, values = in_clause(_FILES_OF_MANY, [one.id for one in gone])
        files = tuple(str(row["asset_id"]) for row in await self._db.fetch_all(sql, values))
        return Merged(into_name=kept.name, from_names=tuple(one.name for one in gone), files=files)

    async def merge(self, into: str, going: Sequence[str], *, actor: Actor) -> Merged | None:
        """Fold several songs into one, in one transaction. None where any of them is gone.

        Every file of the songs going moves to the one kept, and its Music field with it (the
        kernel's trigger). The survivor keeps its name and its cover, and takes a recording and a
        note it has none of from the first song going that has one: which piece of music it is,
        and what somebody wrote about it, are facts the merge must not lose. One `merged` event per
        song going, the survivor as the object, the way a person's merge is recorded. It cannot be
        taken back, which is why the screen weighs it first.
        """
        weighed = await self.weigh_merge(into, going)
        found = await self.merging(into, going)
        if weighed is None or found is None:
            return None
        kept, gone = found
        async with telling(
            self._db, whoever_sees("song", into, *going), About.LIBRARY
        ) as connection:
            await fold(connection, kept, gone)
            await record_merged(connection, kept, gone, actor=actor)
            if weighed.files:
                announce(
                    await who_may_see_this_thing(connection, "song", into, *going), About.LIBRARY
                )
        return weighed

    async def set_favorite(
        self, viewer: Viewer, song_id: str, *, favorite: bool
    ) -> tuple[bool, int | None]:
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            before = await opinion_before(
                connection,
                subject_kind="song",
                subject_id=song_id,
                user_id=viewer.id,
                kind=OpinionKind.FAVORITE,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_FAVORITE, (song_id, viewer.id, int(favorite), now)
                )
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="song",
                subject_id=song_id,
                kind=OpinionKind.FAVORITE,
                before=before,
                after=int(favorite),
                at=now,
            )
        return _opinion_of(rows[0])

    async def set_vault(self, viewer: Viewer, song_id: str, *, vault: bool) -> None:
        """Hide the song from this user, or stop hiding it. See `PhotoSetService.set_vault`:
        hiding a song conceals the FILES that carry it as well as its row (the verdict's own arm),
        so the revocation stamp moves in the same transaction."""
        now = self._now()
        async with visibility_hiding.pressed(
            self._db, viewer.id, "song", song_id, hidden=vault
        ) as connection:
            before = await opinion_before(
                connection,
                subject_kind="song",
                subject_id=song_id,
                user_id=viewer.id,
                kind=OpinionKind.HIDE,
            )
            await connection.execute(
                _SET_VAULT, (song_id, viewer.id, int(vault), now if vault else None, now)
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="song",
                subject_id=song_id,
                kind=OpinionKind.HIDE,
                before=before,
                after=int(vault),
                at=now,
            )
            moved = await bump_stamps_for_object(connection, ObjectType.SONG, song_id)
            announce(moved, About.LIBRARY)

    async def set_artists(self, song_id: str, names: Sequence[str], *, actor: Actor) -> Credited:
        """Set the song's artists, in this order, by hand: a name finds its artist or makes one,
        an artist left credited by nothing goes. One History line on the song, with the names
        before and after, where anything changed. The song's NAME is left as it is."""
        was = await self.get(song_id)
        if was is None:
            return Credited(done=False)
        made = songs.by_user(actor.id) if actor.kind == ACTOR_USER else songs.UNSAID
        async with telling(self._db, whoever_sees("song", song_id), About.LIBRARY) as connection:
            before, after = await songs.credit(
                connection, song_id, list(names), made=made, source=None
            )
            if [one.name for one in before] != [one.name for one in after]:
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="song", id=song_id, name=was.name),
                    payload=json.dumps(
                        {
                            "field": "artists",
                            "before": [one.name for one in before],
                            "after": [one.name for one in after],
                        }
                    ),
                )
                announce(await who_may_see_this_thing(connection, "song", song_id), About.LIBRARY)
        return Credited(done=True, artists=tuple(after))

    async def rename_artist(self, artist_id: str, name: str, *, actor: Actor) -> bool:
        """Rename an artist on every song that credits it (`songs.rename_artist`), one History line
        on each of those songs. False where there is no such artist."""
        async with telling(self._db, EVERY_VIEW, About.LIBRARY) as connection:
            renamed = await songs.rename_artist(connection, artist_id, name)
            if renamed is None:
                return False
            after = songs.cleaned_song(name)
            for song_id in renamed.songs:
                row = list(await connection.execute_fetchall(_ONE, (song_id,)))
                if not row:  # pragma: no cover (read inside the write that holds the credit)
                    continue
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="song", id=song_id, name=str(row[0]["name"])),
                    payload=json.dumps(
                        {"field": "artists", "before": [renamed.before], "after": [after]}
                    ),
                )
            if renamed.songs:
                announce(EVERY_VIEW, About.LIBRARY)
        return True

    async def set_rating(
        self, viewer: Viewer, song_id: str, *, rating: int | None
    ) -> tuple[bool, int | None]:
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            before = await opinion_before(
                connection,
                subject_kind="song",
                subject_id=song_id,
                user_id=viewer.id,
                kind=OpinionKind.RATING,
            )
            rows = list(
                await connection.execute_fetchall(_SET_RATING, (song_id, viewer.id, rating, now))
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="song",
                subject_id=song_id,
                kind=OpinionKind.RATING,
                before=before,
                after=rating,
                at=now,
            )
        return _opinion_of(rows[0])


async def fold(connection: Connection, kept: Song, gone: Sequence[Song]) -> None:
    """Fold `gone` into `kept` inside the caller's write: every file still on them moves to it,
    it takes a recording, a note and artists it has none of from the first song going that has
    one, and the songs going are deleted. Nothing is recorded: see `record_merged`."""
    into = kept.id
    ids = [one.id for one in gone]
    recording = kept.recording_id or next(
        (one.recording_id for one in gone if one.recording_id), None
    )
    notes = kept.notes or next((one.notes for one in gone if one.notes), None)
    await gone_from_hidden.keep(connection, "song", *ids)
    sql, values = in_clause(_MOVE_FILES, ids)
    await connection.execute(sql, [into, *values])
    if recording and not kept.recording_id:
        # One recording is one song (a unique index): the song going lets go of it first.
        for one in gone:
            if one.recording_id == recording:
                await connection.execute(_LET_GO_OF_RECORDING, (one.id,))
        await connection.execute(_TAKE_RECORDING, (recording, into))
    if notes and not kept.notes:
        await connection.execute(_TAKE_NOTES, (notes, into))
    # And the artists, where it credits none: the first song going that credits any.
    if not await songs.credits_of(connection, into):
        await _credit_from_first(connection, into, gone)
    sql, values = in_clause(_DELETE_MANY, ids)
    await connection.execute(sql, values)
    await songs.forget_uncredited_artists(connection)


async def record_merged(
    connection: Connection, kept: Song, gone: Sequence[Song], *, actor: Actor
) -> None:
    """One `merged` event per song going, the survivor as the object, the way a person's merge
    is recorded. Written once, at the press, however many writes the merge then takes."""
    for one in gone:
        await record_event(
            connection,
            actor=actor,
            verb="merged",
            subject=Subject(kind="song", id=one.id, name=one.name),
            object=Object(kind="song", id=kept.id, name=kept.name),
        )


async def _paced(
    song: Song,
    asset_ids: Sequence[str],
    step: Callable[[Connection, str, str], Awaitable[bool]],
    verb: str,
    database: Database,
    actor: Actor,
    acts: dict[str, str] | None = None,
) -> list[str]:
    """`step` over the files in paced pages, each its own write adding the files it moved to the
    press's one act, with its own announcement. The files that moved, in order."""
    moved: list[str] = []
    acts = {} if acts is None else acts
    wanted = list(asset_ids)
    pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=PRESS_HOLD_TARGET_MS)
    start = 0
    while start < len(wanted):
        page = wanted[start : start + pacer.size]
        start += len(page)
        async with database.write() as connection:
            began = time.monotonic()
            landed = [one for one in page if await step(connection, one, song.id)]
            if landed:
                acts[song.id] = await record_press(
                    connection,
                    actor=actor,
                    verb=verb,
                    files=landed,
                    object=Object(kind="song", id=song.id, name=song.name),
                    into=acts.get(song.id),
                )
                announce(await who_may_see_this_thing(connection, "song", song.id), About.LIBRARY)
        moved += landed
        pacer.held((time.monotonic() - began) * 1000)
        if start < len(wanted):
            await asyncio.sleep(pacer.pause)
    return moved


#: The one song service. Held as a part so nothing imports this slice to reach it.
SERVICE: Part[SongService] = Part("songs")
