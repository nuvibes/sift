# SPDX-License-Identifier: AGPL-3.0-or-later
"""What happened to a shelf, a Photo Set or a song, in order: the three things files are put in
one at a time, so their histories name the files added on a day."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from sift.kernel.access import sentences as say
from sift.kernel.access.history import DEFAULT_LIMIT, Actor, Detail, Event, Link, by_of
from sift.kernel.access.history_actors import _names_of, _Who
from sift.kernel.access.history_entity import (
    _bounded,
    _decided_events,
    _grant_events,
    _here,
    _ledger_events,
    _made_event,
    _ordered,
)
from sift.kernel.access.history_sources import _folders_seen
from sift.kernel.access.repository import Repository
from sift.kernel.access.sentences import SIFT, Line, Piece, files
from sift.kernel.access.sentences_things import heading
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice
from sift.kernel.when import day_number
from sift.kernel.where import folder_said

if TYPE_CHECKING:  # pragma: no cover (the registry type, for the annotation only)
    from sift.kernel.workbench import Workbench

_COLLECTION = "SELECT name, owner_id, created_at FROM collections WHERE id = ?"
_PHOTO_SET = (
    "SELECT s.name AS name, s.origin AS origin, s.created_at AS created_at,"
    " s.created_by_kind AS created_by_kind, s.created_by_user_id AS created_by_user_id,"
    " s.folder_id AS folder_id, f.root_id AS folder_root, f.rel_path AS folder_path,"
    " f.name AS folder_name"
    " FROM photo_sets s LEFT JOIN folders f ON f.id = s.folder_id WHERE s.id = ?"
)
_SONG = (
    "SELECT name, created_at, created_by_kind, created_by_via, created_by_user_id"
    " FROM songs WHERE id = ?"
)


# Files put in a shelf or a Photo Set that the ledger did not record, read off `added_at`, only
# those the viewer may see.
# The unary plus keeps each file's check on `ix_workbench_subject`: by the thing's own index the
# check would walk every receipt of the thing once per file in it.
_SHELF_ADDITIONS = splice(
    """
SELECT link.asset_id AS id,
       COALESCE(NULLIF(a.title, ''), NULLIF(a.original_filename, ''),
                (SELECT l.filename FROM asset_locations l
                  WHERE l.asset_id = a.id AND l.status = 'present' ORDER BY l.first_seen_at, l.id LIMIT 1)
               ) AS name,
       link.added_at AS at
  FROM collection_items link
  JOIN assets a ON a.id = link.asset_id
 WHERE link.collection_id = :subject AND {{SEEN}}
   AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects s
                     JOIN workbench_decisions d ON d.id = s.decision_id
                    WHERE s.kind = 'asset' AND s.subject_id = link.asset_id
                      AND d.verb = 'linked' AND +d.object_kind = 'collection'
                      AND +d.object_id = link.collection_id)
 ORDER BY link.added_at, link.asset_id
""",
    SEEN=FILE_SEEN_BY_VIEWER,
)
_SET_ADDITIONS = splice(
    """
SELECT link.asset_id AS id,
       COALESCE(NULLIF(a.title, ''), NULLIF(a.original_filename, ''),
                (SELECT l.filename FROM asset_locations l
                  WHERE l.asset_id = a.id AND l.status = 'present' ORDER BY l.first_seen_at, l.id LIMIT 1)
               ) AS name,
       link.added_at AS at
  FROM photo_set_items link
  JOIN assets a ON a.id = link.asset_id
 WHERE link.photo_set_id = :subject AND {{SEEN}}
   AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects s
                     JOIN workbench_decisions d ON d.id = s.decision_id
                    WHERE s.kind = 'asset' AND s.subject_id = link.asset_id
                      AND d.verb = 'linked' AND +d.object_kind = 'photo_set'
                      AND +d.object_id = link.photo_set_id)
 ORDER BY link.added_at, link.asset_id
""",
    SEEN=FILE_SEEN_BY_VIEWER,
)

# Files a song was named on that the ledger did not record against the song, read off `song_files`.
# Only files the viewer may see.
_SONG_ADDITIONS = splice(
    """
SELECT link.asset_id AS id,
       COALESCE(NULLIF(a.title, ''), NULLIF(a.original_filename, ''),
                (SELECT l.filename FROM asset_locations l
                  WHERE l.asset_id = a.id AND l.status = 'present' ORDER BY l.first_seen_at, l.id LIMIT 1)
               ) AS name,
       link.added_at AS at, link.source AS source,
       CASE WHEN EXISTS (SELECT 1 FROM viewer_assets so
                          WHERE so.asset_id = link.from_asset_id AND so.user_id = :viewer
                            AND (:reveal = 1 OR so.concealed = 0))
            THEN link.from_asset_id END AS origin,
       COALESCE(NULLIF(o.title, ''), o.original_filename) AS origin_name
  FROM song_files link
  JOIN assets a ON a.id = link.asset_id
  LEFT JOIN assets o ON o.id = link.from_asset_id
 WHERE link.song_id = :subject AND {{SEEN}}
   AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects s
                     JOIN workbench_decisions d ON d.id = s.decision_id
                    WHERE s.kind = 'asset' AND s.subject_id = link.asset_id
                      AND d.verb = 'linked' AND +d.object_kind = 'song'
                      AND +d.object_id = link.song_id)
 ORDER BY link.added_at, link.asset_id
""",
    SEEN=FILE_SEEN_BY_VIEWER,
)

#: The most files one day's addition names before it counts them.
_ADDITIONS_NAMED = 50

#: How many of a counted day's files its "Show each" lists (`history_events.FEED_FOLD_SHOWN`).
_ADDITIONS_LISTED = 100


#: How a Photo Set came to be, by `photo_sets.origin`, and who that makes the actor.
_ORIGINS: dict[str, tuple[Actor, str]] = {
    "manual": (Actor.SOMEBODY, ""),
    "download": (Actor.SIFT, " from a download"),
    "folder": (Actor.SIFT, " from a folder"),
    "archive": (Actor.SIFT, " from an archive"),
    # A post read out of file names says names, not a download.
    "filename": (Actor.SIFT, " from the files' names"),
    # Reads old rows: proposing shoots is retired.
    "shoot": (Actor.SIFT, " from a shoot"),
}


async def _from_the_folder(access: Repository, viewer: Viewer, found: Row) -> Line | None:
    """ " from the folder Beach", or None where the folder is gone or not fully visible
    (`kernel.where`)."""
    if found["folder_name"] is None:
        return None
    path, name = str(found["folder_path"] or ""), str(found["folder_name"])
    seen = await _folders_seen(access, viewer, [(str(found["folder_root"]), path)])
    if folder_said(path, seen=seen.get(str(found["folder_root"]), frozenset())) != path:
        return None
    return say.said(" from the folder ", say.folder_named(str(found["folder_id"]), name))


#: How long after a task made a Photo Set a file going in is still that task's filling
#: (`history_events.FEED_FOLD_GAP`).
_FILLED_BY_THE_TASK = 60


def _addition_events(
    own: Piece,
    rows: Sequence[Row],
    *,
    actor: Actor = Actor.SOMEBODY,
    how: say.Part = "",
    until: int | None = None,
) -> list[Event]:
    """One line per day of files put in a shelf or Photo Set that the record did not say. Only a
    task's own filling names an actor."""
    days: dict[tuple[bool, int | None], list[Row]] = {}
    for row in rows:
        at = None if row["at"] is None else int(row["at"])
        theirs = until is not None and at is not None and at <= until
        days.setdefault((theirs, None if at is None else day_number(at)), []).append(row)
    events: list[Event] = []
    for (theirs, _day), day_rows in days.items():
        who = actor if theirs else Actor.SOMEBODY
        count = len(day_rows)
        what: Line = (
            say.listed(
                [(say.thing("asset", str(row["id"]), str(row["name"] or "")),) for row in day_rows]
            )
            if count <= _ADDITIONS_NAMED
            else say.said(files(count))
        )
        moments = [int(row["at"]) for row in day_rows if row["at"] is not None]
        # A counted day opens to its newest files under the line.
        listed = tuple(
            Link(kind="asset", id=str(row["id"]), name=str(row["name"] or ""))
            for row in reversed(day_rows[-_ADDITIONS_LISTED:])
        )
        events.append(
            Event(
                at=max(moments) if moments else None,
                actor=who,
                actor_name=SIFT if who is Actor.SIFT else None,
                kind="added",
                pieces=say.members_added(by_of(who, None), own, what, count, how if theirs else ""),
                detail=(
                    (
                        Detail(
                            kind="asset", words=heading("asset", len(listed), count), links=listed
                        ),
                    )
                    if count > _ADDITIONS_NAMED
                    else ()
                ),
            )
        )
    return events


async def history_of_collection(
    database: Database,
    viewer: Viewer,
    collection_id: str,
    *,
    limit: int = DEFAULT_LIMIT,
    final_queues: Sequence[str] = (),
    bench: Workbench | None = None,
) -> list[Event]:
    """Everything that happened to one shelf, oldest first."""
    kept = _bounded(limit)
    here = await _here(database)
    shelf = await database.fetch_one(_COLLECTION, (collection_id,))
    if shelf is None:
        return []

    # The shelf's maker is named only to an admin.
    own = say.thing("collection", collection_id, str(shelf["name"]))
    owner = None if shelf["owner_id"] is None else str(shelf["owner_id"])
    actor, actor_name = await _user_of(database, viewer, owner)
    events = [
        _made_event(own, int(shelf["created_at"]), actor, actor_name=actor_name, created=True)
    ]
    if "workbench_decisions" in here:
        events.extend(
            _addition_events(
                own,
                await database.fetch_all(
                    _SHELF_ADDITIONS, {**seen_by(viewer), "subject": collection_id}
                ),
            )
        )
    if viewer.is_admin:
        events.extend(await _grant_events(database, viewer, own))
    events.extend(await _decided_events(database, viewer, own, here, final_queues, bench))
    events.extend(await _ledger_events(database, viewer, own, kept))
    return await _ordered(database, viewer, events, kept, None, own)


async def _user_of(
    database: Database, viewer: Viewer, user_id: str | None
) -> tuple[Actor, str | None]:
    """The User who made one of these, with the Username read for an admin alone."""
    names = await _names_of(database, [user_id] if user_id and user_id != viewer.id else [])
    return _Who(viewer=viewer, names=names).of(user_id)


async def history_of_photo_set(
    database: Database,
    viewer: Viewer,
    photo_set_id: str,
    *,
    limit: int = DEFAULT_LIMIT,
    final_queues: Sequence[str] = (),
    bench: Workbench | None = None,
    access: Repository | None = None,
) -> list[Event]:
    """Everything that happened to one Photo Set, oldest first."""
    kept = _bounded(limit)
    here = await _here(database)
    found = await database.fetch_one(_PHOTO_SET, (photo_set_id,))
    if found is None:
        return []

    own = say.thing("photo_set", photo_set_id, str(found["name"]))
    actor, worded = _ORIGINS.get(str(found["origin"]), (Actor.SOMEBODY, ""))
    actor_name: str | None = None
    if found["created_by_kind"] == "user":
        # Created by a person's press, from a folder or by hand: a User's, not a task's.
        maker = found["created_by_user_id"]
        actor, actor_name = await _user_of(database, viewer, None if maker is None else str(maker))
    how: say.Part = worded
    if found["origin"] == "folder" and access is not None:
        how = await _from_the_folder(access, viewer, found) or worded
    events = [_made_event(own, int(found["created_at"]), actor, how, actor_name, created=True)]
    if "workbench_decisions" in here:
        events.extend(
            _addition_events(
                own,
                await database.fetch_all(
                    _SET_ADDITIONS, {**seen_by(viewer), "subject": photo_set_id}
                ),
                actor=actor,
                how=how,
                until=(
                    None
                    if actor is not Actor.SIFT
                    else int(found["created_at"]) + _FILLED_BY_THE_TASK
                ),
            )
        )
    if viewer.is_admin:
        events.extend(await _grant_events(database, viewer, own))
    events.extend(await _decided_events(database, viewer, own, here, final_queues, bench))
    events.extend(await _ledger_events(database, viewer, own, kept))
    return await _ordered(database, viewer, events, kept, access, own)


def _song_events(own: Piece, rows: Sequence[Row]) -> list[Event]:
    """One line per day, source and source file of the files a song was named on."""
    groups: dict[tuple[str | None, str | None, int | None], list[Row]] = {}
    for row in rows:
        at = None if row["at"] is None else int(row["at"])
        source = None if row["source"] is None else str(row["source"])
        origin = None if row["origin"] is None else str(row["origin"])
        groups.setdefault((source, origin, None if at is None else day_number(at)), []).append(row)
    events: list[Event] = []
    for (source, origin, _day), day_rows in groups.items():
        count = len(day_rows)
        what: Line = (
            say.listed(
                [(say.thing("asset", str(row["id"]), str(row["name"] or "")),) for row in day_rows]
            )
            if count <= _ADDITIONS_NAMED
            else say.said(files(count))
        )
        came_from = (
            None
            if origin is None
            else say.thing("asset", origin, str(day_rows[0]["origin_name"] or ""))
        )
        sift = source is not None
        moments = [int(row["at"]) for row in day_rows if row["at"] is not None]
        listed = tuple(
            Link(kind="asset", id=str(row["id"]), name=str(row["name"] or ""))
            for row in reversed(day_rows[-_ADDITIONS_LISTED:])
        )
        events.append(
            Event(
                at=max(moments) if moments else None,
                actor=Actor.SIFT if sift else Actor.SOMEBODY,
                actor_name=SIFT if sift else None,
                kind="added",
                pieces=say.song_named_here(
                    SIFT if sift else None, own, what, count, source, came_from
                ),
                detail=(
                    (
                        Detail(
                            kind="asset", words=heading("asset", len(listed), count), links=listed
                        ),
                    )
                    if count > _ADDITIONS_NAMED
                    else ()
                ),
            )
        )
    return events


async def _song_maker(
    database: Database, viewer: Viewer, row: Row
) -> tuple[Actor, str | None, str]:
    """Who made a song, as its own row says: the actor, the name and the task's phrase."""
    kind, maker = row["created_by_kind"], row["created_by_user_id"]
    if kind == "sift":
        return Actor.SIFT, None, say.from_pass(row["created_by_via"])
    if kind == "user" and maker is not None:
        return *await _user_of(database, viewer, str(maker)), ""
    return Actor.SOMEBODY, None, ""


async def history_of_song(
    database: Database,
    viewer: Viewer,
    song_id: str,
    *,
    limit: int = DEFAULT_LIMIT,
    final_queues: Sequence[str] = (),
    bench: Workbench | None = None,
) -> list[Event]:
    """Everything that happened to one song, oldest first. Unscoped: the route resolves the song
    first."""
    kept = _bounded(limit)
    here = await _here(database)
    found = await database.fetch_one(_SONG, (song_id,))
    if found is None:
        return []
    own = say.thing("song", song_id, str(found["name"]))
    actor, actor_name, how = await _song_maker(database, viewer, found)
    events = [
        _made_event(
            own,
            int(found["created_at"]),
            actor,
            how,
            actor_name,
            created=True,
            via=None if found["created_by_via"] is None else str(found["created_by_via"]),
        )
    ]
    if "workbench_decisions" in here:
        events.extend(
            _song_events(
                own,
                await database.fetch_all(_SONG_ADDITIONS, {**seen_by(viewer), "subject": song_id}),
            )
        )
    events.extend(await _decided_events(database, viewer, own, here, final_queues, bench))
    events.extend(await _ledger_events(database, viewer, own, kept))
    return await _ordered(database, viewer, events, kept, None, own)
