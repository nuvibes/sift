# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import sentences as say
from sift.kernel.access.history_actors import _names_of, _Who
from sift.kernel.access.history_boxes import kept_events
from sift.kernel.access.history_folds import EPISODE_GAP, episodes, removals_on_a_file
from sift.kernel.access.history_line import Actor, Event, by_of
from sift.kernel.access.history_presses import (
    _LEFT_OUT,
    NOBODY_PRESSED,
    Pressers,
    by_pressed,
    read_before,
)
from sift.kernel.access.history_reads import _seconds
from sift.kernel.access.history_unshown import shown_of
from sift.kernel.access.merging import staying
from sift.kernel.access.sentences import A_THING, SIFT, Part, Piece
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row, in_clause, point_read
from sift.kernel.sql_splice import splice

_WATERMARK_SCAN = point_read(
    "history.watermark_scan",
    "SELECT found, scanned_at FROM watermark_scans WHERE asset_id = ?",
)

_SITE_STAYS = staying("'site'", "s.id")

_WATERMARK_READ = point_read(
    "history.watermark_read",
    splice(
        "SELECT COALESCE(s.name, w.site) AS site, w.username AS username, w.text AS text,"
        " w.kind AS kind, w.read_at AS read_at, s.id AS site_id"
        " FROM watermark_reads w LEFT JOIN sites s ON s.id = w.site_id AND {{STAYS}}"
        " WHERE w.asset_id = ?",
        STAYS=_SITE_STAYS,
    ),
)

_WATERMARK_REFUSED = point_read(
    "history.watermark_refused",
    "SELECT created_at FROM watermark_refusals WHERE asset_id = ?",
)

_DOWNLOADED = point_read(
    "history.downloaded",
    splice(
        "SELECT d.id AS id, COALESCE(s.name, d.site) AS site, d.username AS username,"
        " d.created_at AS created_at, d.finished_at AS finished_at, d.state AS state,"
        " s.id AS site_id, d.requested_by AS requested_by"
        " FROM downloads d LEFT JOIN sites s ON s.id = d.site_id AND {{STAYS}}"
        " WHERE d.asset_id = ?"
        " ORDER BY d.id ASC",
        STAYS=_SITE_STAYS,
    ),
)

_ARRIVAL_SLACK = 60

_DERIVATIVES = point_read(
    "history.derivatives",
    "SELECT kind, created_at FROM derivatives WHERE asset_id = ?"
    "\n -- the file's own pictures: a still drawn for somebody's Loop or cover is theirs"
    "\n AND (kind <> 'thumb' OR params = '{}')"
    "\n -- ordered by the clock: a sitting's line is dated by its first build, and a rebuild keeps"
    "\n -- its id and moves created_at forward (`identity._ADD_DERIVATIVE`)"
    "\n ORDER BY created_at ASC",
)

_INDEXED = point_read(
    "history.indexed",
    "SELECT indexed_at, revision FROM semantic_indexed WHERE asset_id = ? ORDER BY indexed_at",
)

_FACES_OFF = point_read(
    "history.faces_off",
    "SELECT created_at FROM face_removals WHERE asset_id = ?",
)

_FACES_ASIDE = point_read(
    "history.faces_aside",
    "SELECT created_at FROM face_ignored WHERE asset_id = ?",
)

_RULED_OUT = point_read(
    "history.ruled_out",
    splice(
        """
SELECT p.id AS person_id, p.name AS name, r.refused_at AS refused_at
  FROM asset_person_refusals r
  JOIN people p ON p.id = r.person_id
 WHERE r.asset_id = ? AND {{STAYS}}
""",
        STAYS=staying("'person'", "p.id"),
    ),
)

_HIDDEN = point_read(
    "history.hidden",
    "SELECT hidden, hidden_at FROM asset_user_state WHERE asset_id = ? AND user_id = ?",
)

_MUSIC_PRINT = point_read(
    "history.music_fingerprint",
    "SELECT computed_at, length(fingerprint) AS size FROM audio_fingerprints WHERE asset_id = ?",
)

_MUSIC_ASKED = point_read(
    "history.music_lookup",
    """
SELECT l.status AS status, l.looked_up_at AS looked_up_at, l.title AS title,
       EXISTS (
         SELECT 1 FROM workbench_decision_subjects s
           JOIN workbench_decisions d ON d.id = s.decision_id
          WHERE s.kind = 'asset' AND s.subject_id = l.asset_id
            AND (CASE WHEN d.verb = 'song_named' AND json_valid(d.payload)
                      THEN json_extract(d.payload, '$.source') END) = 'acoustid'
       ) AS song_said
  FROM music_lookups l
 WHERE l.asset_id = ?
""",
)

_DETAILS_READ = point_read(
    "history.details_read",
    "SELECT probed_at FROM asset_probes WHERE asset_id = ?",
)

# quirk: SQLite passes over an index on a column written with a unary plus
_WAITING_MATCH = point_read(
    "history.asked_waiting",
    "SELECT b.name AS box, m.found_at AS found_at"
    " FROM asset_stash_box_matches m JOIN stash_boxes b ON b.id = m.box_id"
    " WHERE m.asset_id = ? AND +m.state = 'waiting'",
)


def _named_site(row: Row) -> Piece | None:
    if row["site_id"] is None or not row["site"]:
        return None
    return say.thing("site", str(row["site_id"]), str(row["site"]))


async def _unread_sources(
    database: Database,
    viewer: Viewer,
    file: Piece,
    *,
    here: set[str],
    hides_recorded: bool,
    filed_by_watermark: bool,
    arrived: tuple[int, object] | None = None,
    pressers: Pressers = NOBODY_PRESSED,
) -> list[Event]:
    events: list[Event] = []
    events.extend(await _watermark_events(database, file, here, filed_by_watermark, pressers))
    events.extend(await _download_events(database, viewer, file, here, arrived))
    events.extend(await _built_events(database, file, here, pressers))
    events.extend(await _faces_off_events(database, file, here))
    events.extend(await _hidden_events(database, viewer, file, hides_recorded))
    if {"stash_box_kept", "stash_boxes"} <= here:
        events.extend(await kept_events(database, file))
    events.extend(await _passes_said(database, file, here=here, arrived=arrived, pressers=pressers))
    return events


async def _watermark_events(
    database: Database,
    file: Piece,
    here: set[str],
    filed_by_watermark: bool,
    pressers: Pressers,
) -> list[Event]:
    events: list[Event] = []
    if "watermark_scans" in here:
        for row in await database.fetch_all(_WATERMARK_SCAN, (file.id,)):
            if not int(row["found"]):
                at = int(row["scanned_at"])
                actor, actor_name, by = by_pressed(pressers.of(_WATERMARK_SCAN.name, at))
                events.append(
                    Event(
                        at=at,
                        actor=actor,
                        actor_name=actor_name,
                        kind="watermark",
                        pieces=say.watermark_none(file, by=by),
                        via="watermark",
                        routine=by is None,
                    )
                )
    if "watermark_reads" in here:
        for row in await database.fetch_all(_WATERMARK_READ, (file.id,)):
            at = int(row["read_at"])
            actor, actor_name, by = by_pressed(pressers.of(_WATERMARK_READ.name, at))
            events.append(
                Event(
                    at=at,
                    actor=actor,
                    actor_name=actor_name,
                    kind="watermark",
                    pieces=say.watermark_found(
                        file,
                        row["kind"],
                        row["text"],
                        _named_site(row) if filed_by_watermark else None,
                        row["username"],
                        filed=filed_by_watermark,
                        by=by,
                    ),
                    via="watermark",
                )
            )
    if "watermark_refusals" in here:
        for row in await database.fetch_all(_WATERMARK_REFUSED, (file.id,)):
            events.append(
                Event(
                    at=int(row["created_at"]),
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="watermark",
                    pieces=say.watermark_refused(file),
                )
            )
    return events


_USERNAME_ON = "SELECT id FROM usernames WHERE name = ? COLLATE NOCASE AND site_id = ?"
_USERNAMES_ON = (
    "SELECT id, site_id, name FROM usernames WHERE name COLLATE NOCASE IN (?*)"
    " AND site_id IS NOT NULL"
)
_SITE_CALLED = "SELECT id FROM sites WHERE name = ? COLLATE NOCASE"


async def _told_where(
    database: Database, viewer: Viewer, rows: list[Row]
) -> dict[str, tuple[Part, object]]:
    told: dict[str, tuple[Part, object]] = {}
    for row in rows:
        sites = (
            [str(row["site_id"])]
            if row["site_id"]
            else [str(one["id"]) for one in await database.fetch_all(_SITE_CALLED, (row["site"],))]
        )
        if not sites or set(sites) - await shown_of(database, viewer, "site", sites):
            told[str(row["id"])] = (A_THING["site"], None)
            continue
        found = await database.fetch_all(_USERNAME_ON, (row["username"] or "", row["site_id"]))
        named = [str(one["id"]) for one in found]
        seen = await shown_of(database, viewer, "username", named or [""])
        shown = bool(named) and set(named) <= seen
        told[str(row["id"])] = (_named_site(row) or row["site"], row["username"] if shown else None)
    return told


async def _usernames_linked(database: Database, rows: list[Row]) -> dict[tuple[str, str], Piece]:
    names = sorted({str(row["username"]) for row in rows if row["username"] and row["site_id"]})
    if not names:
        return {}
    statement, bound = in_clause(_USERNAMES_ON, names)
    return {
        (str(one["site_id"]), str(one["name"]).casefold()): say.thing(
            "username", str(one["id"]), str(one["name"])
        )
        for one in await database.fetch_all(statement, bound)
    }


async def _download_events(
    database: Database,
    viewer: Viewer,
    file: Piece,
    here: set[str],
    arrived: tuple[int, object] | None,
) -> list[Event]:
    events: list[Event] = []
    if "downloads" in here:
        landing = True
        downloads = list(await database.fetch_all(_DOWNLOADED, (file.id,)))
        told = {} if viewer.is_admin else await _told_where(database, viewer, downloads)
        linked = await _usernames_linked(database, downloads)
        asked = _Who(
            viewer=viewer,
            names=await _names_of(
                database, [str(row["requested_by"]) for row in downloads if row["requested_by"]]
            ),
        )
        for row in downloads:
            finished = row["finished_at"]
            moment = int(finished if finished is not None else row["created_at"])
            landed = (
                landing
                and arrived is not None
                and row["state"] == "done"
                and int(row["created_at"]) <= arrived[0] + _ARRIVAL_SLACK
            )
            landing = landing and not landed
            actor, actor_name = (
                (Actor.SIFT, SIFT)
                if row["requested_by"] is None
                else asked.of(str(row["requested_by"]))
            )
            site, username = told.get(
                str(row["id"]), (_named_site(row) or row["site"], row["username"])
            )
            if username:
                way = linked.get((str(row["site_id"]), str(username).casefold()))
                username = way or username
            events.append(
                Event(
                    at=min(moment, arrived[0]) if landed and arrived is not None else moment,
                    actor=actor,
                    actor_name=actor_name,
                    kind="downloaded",
                    pieces=say.downloaded(
                        file,
                        site,
                        username,
                        arrived[1] if landed and arrived is not None else None,
                        by=by_of(actor, actor_name),
                    ),
                    landed=landed,
                )
            )
    return events


async def _built_events(
    database: Database, file: Piece, here: set[str], pressers: Pressers
) -> list[Event]:
    events: list[Event] = []
    built = list(await database.fetch_all(_DERIVATIVES, (file.id,)))
    for run in episodes([int(row["created_at"]) for row in built]):
        at = int(built[run[0]]["created_at"])
        actor, actor_name, by = by_pressed(pressers.of(_DERIVATIVES.name, at))
        events.append(
            Event(
                at=at,
                actor=actor,
                actor_name=actor_name,
                kind="ready",
                pieces=say.made_ready(
                    file, [str(built[position]["kind"]) for position in run], by=by
                ),
                routine=by is None,
            )
        )
    if "semantic_indexed" in here:
        rows = await database.fetch_all(_INDEXED, (file.id,))
        for position, row in enumerate(rows):
            at = _seconds(row["indexed_at"]) or 0
            again = position > 0 and row["revision"] != rows[0]["revision"]
            actor, actor_name, by = by_pressed(pressers.of(_INDEXED.name, at))
            events.append(
                Event(
                    at=at,
                    actor=actor,
                    actor_name=actor_name,
                    kind="ready",
                    pieces=say.read_its_meaning(file, by=by, again=again),
                    routine=by is None,
                )
            )
    return events


async def _faces_off_events(database: Database, file: Piece, here: set[str]) -> list[Event]:
    events: list[Event] = []
    if "face_removals" in here:
        taken = list(await database.fetch_all(_FACES_OFF, (file.id,)))
        if taken:
            moments = [_seconds(row["created_at"]) for row in taken]
            told = [one for one in moments if one is not None]
            events.append(
                Event(
                    at=max(told) if told else None,
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="face_off",
                    pieces=say.faces_taken_off(file, len(taken)),
                )
            )
    if "face_ignored" in here:
        aside = list(await database.fetch_all(_FACES_ASIDE, (file.id,)))
        if aside:
            moments = [_seconds(row["created_at"]) for row in aside]
            told = [one for one in moments if one is not None]
            events.append(
                Event(
                    at=max(told) if told else None,
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="face_off",
                    pieces=say.faces_set_aside(file, len(aside)),
                )
            )
    refused = list(await database.fetch_all(_RULED_OUT, (file.id,)))
    told_by = (
        await removals_on_a_file(database, str(file.id))
        if refused and {"workbench_decisions", "workbench_decision_subjects"} <= here
        else {}
    )
    for row in refused:
        events.append(
            Event(
                at=int(row["refused_at"]),
                actor=Actor.SOMEBODY,
                actor_name=None,
                kind="ruled_out",
                pieces=say.person_refused(
                    say.thing("person", str(row["person_id"]), str(row["name"])), file
                ),
                receipt=told_by.get((str(row["person_id"]), int(row["refused_at"]))),
            )
        )
    return events


_CARRIED = point_read(
    "history.carried", "SELECT user_id, at FROM held_carried WHERE asset_id = ? AND held = ?"
)


async def carried_at(database: Database, file: str, held: str) -> dict[str, int]:
    rows = await database.fetch_all(_CARRIED, (file, held))
    return {str(row["user_id"]): int(row["at"]) for row in rows}


def given(carried: int | None, written: object) -> bool:
    return carried is not None and written is not None and abs(int(str(written)) - carried) <= 2


async def _hidden_events(
    database: Database, viewer: Viewer, file: Piece, hides_recorded: bool
) -> list[Event]:
    events: list[Event] = []
    rows = await database.fetch_all(_HIDDEN, (file.id, viewer.id))
    carried = await carried_at(database, file.id or "", "hidden")
    for row in rows:
        if int(row["hidden"]) and given(carried.get(viewer.id), row["hidden_at"]):
            events.append(
                Event(
                    at=int(row["hidden_at"]),
                    actor=Actor.SIFT,
                    actor_name=SIFT,
                    kind="hidden",
                    pieces=say.kept_hidden(file),
                )
            )
            return events
    if not hides_recorded:
        for row in rows:
            if int(row["hidden"]) and row["hidden_at"] is not None:
                events.append(
                    Event(
                        at=int(row["hidden_at"]),
                        actor=Actor.YOU,
                        actor_name=None,
                        kind="hidden",
                        pieces=say.hidden_here(file),
                    )
                )
    return events


async def _passes_said(
    database: Database,
    file: Piece,
    *,
    here: set[str],
    arrived: tuple[int, object] | None,
    pressers: Pressers = NOBODY_PRESSED,
) -> list[Event]:
    events: list[Event] = []
    if "audio_fingerprints" in here:
        events += await _music_printed(database, file, pressers)
    if {"music_lookups", "workbench_decisions", "workbench_decision_subjects"} <= here:
        events += await _music_asked(database, file, pressers)
    events += await _left_out(database, file, pressers)
    recorded = {"workbench_decisions", "workbench_decision_subjects"} <= here
    events += await _details_read(database, file, pressers, arrived, recorded=recorded)
    if {"asset_stash_box_matches", "stash_boxes"} <= here:
        events += await _matches_waiting(database, file, pressers)
    return events


async def _music_printed(database: Database, file: Piece, pressers: Pressers) -> list[Event]:
    events: list[Event] = []
    for row in await database.fetch_all(_MUSIC_PRINT, (file.id,)):
        at = int(row["computed_at"])
        actor, actor_name, by = by_pressed(pressers.of(_MUSIC_PRINT.name, at))
        events.append(
            Event(
                at=at,
                actor=actor,
                actor_name=actor_name,
                kind="scanned",
                pieces=say.music_fingerprinted(file, empty=not int(row["size"] or 0), by=by),
                routine=by is None,
            )
        )
    return events


async def _music_asked(database: Database, file: Piece, pressers: Pressers) -> list[Event]:
    events: list[Event] = []
    for row in await database.fetch_all(_MUSIC_ASKED, (file.id,)):
        status = str(row["status"])
        if status == "named" and int(row["song_said"]):
            continue
        at = int(row["looked_up_at"])
        actor, actor_name, by = by_pressed(pressers.of(_MUSIC_ASKED.name, at))
        events.append(
            Event(
                at=at,
                actor=actor,
                actor_name=actor_name,
                kind="asked",
                pieces=say.acoustid_answered(file, status, row["title"], by=by),
            )
        )
    return events


async def _left_out(database: Database, file: Piece, pressers: Pressers) -> list[Event]:
    events: list[Event] = []
    for row in await database.fetch_all(_LEFT_OUT, (file.id,)):
        at = int(row["at"])
        product = str(row["product"])
        actor, actor_name, by = by_pressed(pressers.of_verdict(product, at))
        events.append(
            Event(
                at=at,
                actor=actor,
                actor_name=actor_name,
                kind="left_out",
                pieces=say.could_not(file, product, again=bool(int(row["transient"])), by=by),
            )
        )
    return events


async def _details_read(
    database: Database,
    file: Piece,
    pressers: Pressers,
    arrived: tuple[int, object] | None,
    *,
    recorded: bool,
) -> list[Event]:
    events: list[Event] = []
    taken_in = None if arrived is None else arrived[0] + EPISODE_GAP
    for row in await database.fetch_all(_DETAILS_READ, (file.id,)):
        if taken_in is not None and int(row["probed_at"]) <= taken_in:
            continue
        at = int(row["probed_at"])
        actor, actor_name, by = by_pressed(pressers.of(_DETAILS_READ.name, at))
        again = recorded and bool(await read_before(database, {"read": ([file.id or ""], at)}))
        events.append(
            Event(
                at=at,
                actor=actor,
                actor_name=actor_name,
                kind="ready",
                pieces=say.details_read(file, by=by, again=again),
                routine=by is None,
            )
        )
    return events


async def _matches_waiting(database: Database, file: Piece, pressers: Pressers) -> list[Event]:
    events: list[Event] = []
    for row in await database.fetch_all(_WAITING_MATCH, (file.id,)):
        at = int(row["found_at"])
        actor, actor_name, by = by_pressed(pressers.of(_WAITING_MATCH.name, at))
        events.append(
            Event(
                at=at,
                actor=actor,
                actor_name=actor_name,
                kind="asked",
                pieces=say.asked_and_waiting(str(row["box"]), file, by=by),
            )
        )
    return events
