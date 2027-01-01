# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from sift.kernel.access import sentences as say
from sift.kernel.access.history_actors import (
    MADE_BY_BOX,
    _names_of,
    _via_of_source,
    _Who,
    actor_of_source,
)
from sift.kernel.access.history_boxes import (
    BOX_OF_A_ROW,
    _by_hand,
    _filled_said,
    _wrote,
    box_filled_in,
    enriched_by_box,
    field_word,
    files_of_filing,
    kept_events,
    kept_line,
    runs_not_drawn,
    stash_box_tables_in,
)
from sift.kernel.access.history_events import verdict_of
from sift.kernel.access.history_faces import (
    SCAN_FACTS,
    _faces_found,
    face_matches_of_asset,
    face_run_events,
    face_sures,
    is_face_match,
    looked,
    recognized_lines,
)
from sift.kernel.access.history_filings import _filed_events, _named_events, _Pane, _tagged_events
from sift.kernel.access.history_folds import (
    EPISODE_GAP,
    _one_line_per_act,
    _one_line_per_download,
    _one_line_per_face_act,
    _one_processed_line,
    _said_by,
    episodes,
    one_line_per_face_answer,
    one_line_per_kept,
    receipts_on_a_file,
)
from sift.kernel.access.history_ledger import (
    _EVENT_KINDS,
    _LINKED_KINDS,
    COUNTED_ON_ITS_PAGE,
    LINK_VERBS,
    Lent,
    details_of,
    granted_to,
    ledger_events,
    share_makers,
)
from sift.kernel.access.history_line import (
    CAUSE_ORDER,
    CAUSE_RANK,
    DEFAULT_LIMIT,
    EVERY_LINE,
    KINDS,
    LINK_KINDS,
    MAX_LIMIT,
    VIAS,
    Actor,
    Detail,
    Event,
    FaceAnswer,
    KeptAnswer,
    Link,
    Undo,
    by_of,
    link_of_piece,
    ordered,
    piece_of,
)
from sift.kernel.access.history_passes import _unread_sources, carried_at, given
from sift.kernel.access.history_reads import _TABLES, _seconds
from sift.kernel.access.history_receipts import (
    _decision_events,
    _receipt_objects,
    faces_answered_of,
    faces_beside,
    files_called,
    files_of_decisions,
    kept_answers_of,
    the_file_named,
    titled,
)
from sift.kernel.access.history_sources import (
    _ADDED,
    _ASKED,
    _CONFIRMED,
    _DECIDED,
    _ENRICHED,
    _FACE_SCAN,
    _FACES_FOUND,
    _FIRST_PLACE,
    _GRANTS,
    _MADE_INTO,
    _MOVES,
    _PRODUCED,
    _REJECTED,
    LEDGER_SAID,
    MOST_COPIES,
    Pressers,
    _move_events,
    arrived_in,
    by_pressed,
    folder_ids,
    folders_on,
    landing_folders,
    press_lines,
    pressers_of,
)
from sift.kernel.access.repository import Repository
from sift.kernel.access.sentences import (
    SIFT,
    VANTAGE_FILE,
    Piece,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row
from sift.kernel.urls import scene_page
from sift.kernel.vocabulary import (
    FACE_SAID_NO,
    FACE_SAID_YES,
)

__all__ = [
    "BOX_OF_A_ROW",
    "CAUSE_ORDER",
    "CAUSE_RANK",
    "COUNTED_ON_ITS_PAGE",
    "DEFAULT_LIMIT",
    "EPISODE_GAP",
    "EVERY_LINE",
    "KINDS",
    "LINK_KINDS",
    "LINK_VERBS",
    "MADE_BY_BOX",
    "MAX_LIMIT",
    "MOST_COPIES",
    "VIAS",
    "_DECIDED",
    "_EVENT_KINDS",
    "_LINKED_KINDS",
    "Actor",
    "Detail",
    "Event",
    "FaceAnswer",
    "KeptAnswer",
    "Lent",
    "Link",
    "Undo",
    "_Who",
    "_by_hand",
    "_decision_events",
    "_move_events",
    "_names_of",
    "_one_line_per_download",
    "_one_processed_line",
    "_via_of_source",
    "actor_of_source",
    "box_filled_in",
    "by_of",
    "details_of",
    "enriched_by_box",
    "episodes",
    "face_matches_of_asset",
    "face_sures",
    "faces_answered_of",
    "field_word",
    "files_called",
    "files_of_decisions",
    "files_of_filing",
    "history_of_asset",
    "is_face_match",
    "kept_answers_of",
    "kept_events",
    "kept_line",
    "ledger_events",
    "link_of_piece",
    "one_line_per_face_answer",
    "one_line_per_kept",
    "ordered",
    "piece_of",
    "recognized_lines",
    "runs_not_drawn",
    "share_makers",
    "stash_box_tables_in",
    "the_file_named",
    "titled",
]

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.workbench import Workbench


_FEATURE_TABLES = (
    "file_moves",
    "watermark_scans",
    "watermark_reads",
    "watermark_refusals",
    "downloads",
    "semantic_indexed",
    "face_removals",
    "face_ignored",
    "stash_box_kept",
    "asset_stash_box_matches",
    "stash_box_scans",
    "stash_boxes",
    "face_scans",
    "face_confirmations",
    "face_rejections",
    "face_tracks",
    "produced_files",
    "workbench_decisions",
    "workbench_decision_subjects",
    "audio_fingerprints",
    "music_lookups",
)


async def _file_named(access: Repository, viewer: Viewer, asset_id: object) -> Link | None:
    if asset_id is None:
        return None
    found = str(asset_id)
    locations = await access.locations(viewer, found)
    if not locations:
        return None
    return Link(kind="asset", id=found, name=locations[0].filename)


async def history_of_asset(
    database: Database,
    access: Repository,
    viewer: Viewer,
    asset_id: str,
    *,
    limit: int = EVERY_LINE,
    final_queues: Sequence[str] = (),
    bench: Workbench | None = None,
) -> list[Event]:
    kept = max(1, limit)
    present = {str(row["name"]) for row in await database.fetch_all(_TABLES)}
    here = {name for name in _FEATURE_TABLES if name in present}

    added = await database.fetch_one(_ADDED, (asset_id,))
    if added is None:
        return []

    pane = await _pane_of(database, access, viewer, asset_id, present=present, here=here)
    events = await _arrival_events(pane, added, final_queues=final_queues, bench=bench)
    pane.by_receipt = (
        await receipts_on_a_file(database, asset_id)
        if {"workbench_decisions", "workbench_decision_subjects"} <= here
        else {}
    )
    told = await ledger_events(
        database,
        viewer,
        here=VANTAGE_FILE,
        kind="asset",
        subject_id=asset_id,
        grants_as="item",
        limit=kept,
        lent=pane.lent,
        own=pane.file,
    )
    events.extend(await _named_events(pane))
    events.extend(await _tagged_events(pane))
    events.extend(await _filed_events(pane))
    events.extend(await _stash_box_events(pane))
    events.extend(await _face_scan_events(pane, kept))
    events.extend(await _face_answer_events(pane))
    events.extend(await _copy_events(pane))
    events.extend(await _share_events(pane))
    return await _folded(pane, events, told, added, kept)


async def _folders_named(
    database: Database, moves: Sequence[Row], first_place: Row | None
) -> tuple[dict[tuple[str, str], str], str | None]:
    arrived_at = (
        (str(moves[0]["from_root_id"]), str(moves[0]["from_rel_path"]))
        if moves
        else (
            str(first_place["root_id"]),
            str(first_place["archive_rel_path"] or first_place["rel_path"]),
        )
        if first_place is not None
        else None
    )
    named = await folder_ids(database, landing_folders(moves, arrived_at))
    if arrived_at is None:
        return named, None
    return named, named.get((arrived_at[0], say.moved_into(arrived_at[1])))


def _places_named(moves: Sequence[Row], first_place: Row | None) -> list[tuple[str, str]]:
    places = [
        (str(row[root]), str(row[side]))
        for row in moves
        for root, side in (("from_root_id", "from_rel_path"), ("root_id", "to_rel_path"))
    ]
    if first_place is not None:
        first_path = first_place["archive_rel_path"] or first_place["rel_path"]
        places.append((str(first_place["root_id"]), str(first_path)))
    return places


async def _pane_of(
    database: Database,
    access: Repository,
    viewer: Viewer,
    asset_id: str,
    *,
    present: set[str],
    here: set[str],
) -> _Pane:
    from sift.kernel.vocabulary import LEDGER_QUEUE

    moves = list(await database.fetch_all(_MOVES, (asset_id,))) if "file_moves" in here else []
    first_place = await database.fetch_one(_FIRST_PLACE, (asset_id,))
    places = _places_named(moves, first_place)
    folders_seen, tops = await folders_on(access, viewer, places) if places else ({}, {})
    arrival_folder = arrived_in(moves, first_place, folders_seen, viewer)
    named_folders, arrival_folder_id = await _folders_named(database, moves, first_place)
    produced = (
        list(await database.fetch_all(_PRODUCED, (asset_id,))) if "produced_files" in here else []
    )
    made_into = (
        list(await database.fetch_all(_MADE_INTO, (asset_id, MOST_COPIES)))
        if "produced_files" in here
        else []
    )
    decided = (
        list(
            await database.fetch_all(
                _DECIDED, {**verdict_of(viewer), "subject": asset_id, "ledger": LEDGER_QUEUE}
            )
        )
        if {"workbench_decisions", "workbench_decision_subjects"} <= here
        else []
    )
    worded = [
        str(row["id"]) for row in decided if row["verb"] is not None and row["verb"] != "decided"
    ]
    receipt_objects = await _receipt_objects(database, worded) if worded else {}
    pressers = await pressers_of(database, viewer, asset_id, present=present)
    who = _Who(
        viewer=viewer,
        names=await _names_of(
            database,
            [str(row["moved_by"]) for row in moves if row["moved_by"] is not None]
            + [str(row["produced_by"]) for row in produced if row["produced_by"] is not None]
            + [str(row["produced_by"]) for row in made_into if row["produced_by"] is not None]
            + [str(row["user_id"]) for row in decided if row["user_id"] is not None],
        ),
    )
    return _Pane(
        database=database,
        access=access,
        viewer=viewer,
        asset_id=asset_id,
        called=(await files_called(database, [asset_id])).get(asset_id, say.A_THING["asset"]),
        present=present,
        here=here,
        moves=moves,
        folders_seen=folders_seen,
        tops=tops,
        arrival_folder=arrival_folder,
        folder_ids=named_folders,
        arrival_folder_id=arrival_folder_id,
        produced=produced,
        made_into=made_into,
        decided=decided,
        receipt_objects=receipt_objects,
        pressers=pressers,
        who=who,
    )


def _said_by_its_move(row: Row, moves: Sequence[Row]) -> bool:
    if row["verb"] not in ("renamed", "moved"):
        return False
    made = say.payload_of(row["payload"]).get("moves")
    return isinstance(made, list) and len(made) == 1 and made[0] in {one["id"] for one in moves}


async def _arrival_events(
    pane: _Pane, added: Row, *, final_queues: Sequence[str], bench: Workbench | None
) -> list[Event]:
    database, viewer, asset_id, here = pane.database, pane.viewer, pane.asset_id, pane.here
    arrival_folder, moves, who = pane.arrival_folder, pane.moves, pane.who
    decided = [one for one in pane.decided if not _said_by_its_move(one, moves)]
    from sift.kernel.access.history_events import arrival_of

    arrival = (
        await arrival_of(database, viewer, asset_id)
        if {"workbench_decisions", "workbench_decision_subjects"} <= here
        else None
    )
    events: list[Event] = [
        Event(
            at=int(added["added_at"]),
            actor=Actor.SIFT,
            actor_name=SIFT,
            kind="added",
            pieces=(
                say.added_by(pane.file, arrival.actor_id, say.payload_of(arrival.payload))
                if arrival is not None and arrival.actor_id and say.from_pass(arrival.actor_id)
                else say.added(
                    pane.file,
                    added["original_filename"],
                    None if arrival_folder is None else arrival_folder[0],
                    None if arrival_folder is None else arrival_folder[1],
                    pane.arrival_folder_id,
                )
            ),
        )
    ]
    events.extend(
        _move_events(moves, who, pane.file, pane.folders_seen, pane.folder_ids, pane.tops)
        if moves
        else ()
    )
    from sift.kernel.access.worded import decided_said, lines_under

    said = await decided_said(database, bench, viewer, decided, own=pane.file)
    events.extend(
        _decision_events(
            decided,
            who,
            final=frozenset(final_queues),
            bench=bench,
            named=pane.receipt_objects,
            lines={key: line.pieces for key, line in said.items()},
            under=lines_under(said),
            own=pane.file,
            beside=await faces_beside(database, decided, asset_id=pane.asset_id),
        )
    )
    return events


async def _stash_box_events(pane: _Pane) -> list[Event]:
    database, asset_id, here, pressers = pane.database, pane.asset_id, pane.here, pane.pressers
    events: list[Event] = []
    if {"asset_stash_box_matches", "stash_boxes"} <= here:
        for row in await database.fetch_all(_ENRICHED, (asset_id,)):
            box = str(row["box"])
            by_hand = None if row["automatic"] is None else not bool(row["automatic"])
            grade = None if row["grade"] is None else str(row["grade"])
            page = scene_page(str(row["endpoint"] or ""), row["remote_id"])
            events.append(
                Event(
                    at=None if row["decided_at"] is None else int(row["decided_at"]),
                    actor=Actor.STASH_BOX,
                    actor_name=box,
                    kind="enriched",
                    pieces=say.recognized(
                        box, by_hand, _filled_said(row["applied"]), file=pane.file, grade=grade
                    ),
                    by_hand=by_hand,
                    grade=grade,
                    away=None if page is None else (say.open_on(box), page),
                    wrote=_wrote(row["applied"]),
                    via="stash",
                )
            )
    if {"stash_box_scans", "stash_boxes"} <= here:
        for row in await database.fetch_all(_ASKED, (asset_id,)):
            asked_at = int(row["scanned_at"])
            actor, actor_name, by = by_pressed(pressers.of(_ASKED.name, asked_at))
            events.append(
                Event(
                    at=asked_at,
                    actor=actor,
                    actor_name=actor_name,
                    kind="asked",
                    pieces=say.asked_and_found_nothing(
                        str(row["box"]), pane.file, int(row["asks"]), by=by
                    ),
                    routine=by is None,
                )
            )
    return events


async def _face_scan_events(pane: _Pane, kept: int) -> list[Event]:
    database, viewer, asset_id, here = pane.database, pane.viewer, pane.asset_id, pane.here
    if "face_scans" not in here:
        return []
    tracks = (
        list(await database.fetch_all(_FACES_FOUND, (asset_id,))) if "face_tracks" in here else []
    )
    seen = _faces_found(tracks, asks=viewer.is_admin)
    if {"workbench_decisions", "workbench_decision_subjects"} <= here and (
        runs := await face_run_events(
            database, viewer, pane.file, seen=seen, pressers=pane.pressers, limit=kept
        )
    ):
        return runs
    events: list[Event] = []
    for row in await database.fetch_all(_FACE_SCAN, (asset_id,)):
        scanned_at = _seconds(row["scanned_at"])
        actor, actor_name, by = by_pressed(pane.pressers.of(_FACE_SCAN.name, scanned_at))
        facts = {key: row[key] for key in SCAN_FACTS}
        events.append(
            Event(
                at=scanned_at,
                actor=actor,
                actor_name=actor_name,
                kind="face_run",
                pieces=looked(pane.file, facts, seen, by),
            )
        )
    return events


async def _face_answer_events(pane: _Pane) -> list[Event]:
    database, asset_id, here, by_receipt = pane.database, pane.asset_id, pane.here, pane.by_receipt
    events: list[Event] = []
    events.extend(
        await face_matches_of_asset(database, pane.file, tables=sorted(here), by_receipt=by_receipt)
    )
    if "face_confirmations" in here:
        for row in await database.fetch_all(_CONFIRMED, (asset_id,)):
            events.append(
                Event(
                    at=_seconds(row["created_at"]),
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="confirmed",
                    pieces=say.agreed_to_be(
                        say.thing("person", str(row["person_id"]), str(row["name"])), pane.file
                    ),
                    faces=((str(row["person_id"]), asset_id, FACE_SAID_YES),),
                )
            )
    if {"face_rejections", "face_tracks"} <= here:
        for row in await database.fetch_all(_REJECTED, (asset_id,)):
            events.append(
                Event(
                    at=_seconds(row["created_at"]),
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="rejected",
                    pieces=say.refused_as(
                        say.thing("person", str(row["person_id"]), str(row["name"])), pane.file
                    ),
                    faces=((str(row["person_id"]), asset_id, FACE_SAID_NO),),
                )
            )
    return events


async def _copy_events(pane: _Pane) -> list[Event]:
    access, viewer, who = pane.access, pane.viewer, pane.who
    events: list[Event] = []
    for row in pane.produced:
        actor, name = who.of(None if row["produced_by"] is None else str(row["produced_by"]))
        named = await _file_named(access, viewer, row["source_asset_id"])
        how = str(row["operation"])
        events.append(
            Event(
                at=int(row["produced_at"]),
                actor=actor,
                actor_name=name,
                kind="copied_from",
                pieces=say.said(
                    say.copied_from(
                        by_of(actor, name),
                        how,
                        pane.file,
                        None if named is None else piece_of(named),
                    ),
                    say.over_its_size(row["target_bytes"], row["size_bytes"]),
                ),
                how=how,
            )
        )
    for row in pane.made_into:
        actor, name = who.of(None if row["produced_by"] is None else str(row["produced_by"]))
        made = await _file_named(access, viewer, row["asset_id"])
        if made is None:
            continue
        how = str(row["operation"])
        events.append(
            Event(
                at=int(row["produced_at"]),
                actor=actor,
                actor_name=name,
                kind="copied_into",
                pieces=say.said(
                    say.copied_into(by_of(actor, name), how, pane.file, piece_of(made)),
                    say.over_its_size(row["target_bytes"], row["size_bytes"]),
                ),
                how=how,
            )
        )
    return events


async def _share_events(pane: _Pane) -> list[Event]:
    database, viewer, asset_id = pane.database, pane.viewer, pane.asset_id
    events: list[Event] = []
    if viewer.is_admin:
        granted = list(await database.fetch_all(_GRANTS, {"file": asset_id}))
        makers = await share_makers(database, viewer, "asset", asset_id, granted)
        carried = await carried_at(database, asset_id, "restricted")
        for row, (maker, maker_name) in zip(granted, makers, strict=True):
            shared = str(row["effect"]) == "share"
            mine = None if row["to_group"] else carried.get(str(row["user_id"]))
            if not shared and given(mine, row["created_at"]):
                events.append(
                    Event(
                        at=int(row["created_at"]),
                        actor=Actor.SIFT,
                        actor_name=SIFT,
                        kind="shared",
                        pieces=say.kept_private(granted_to(row), pane.file),
                    )
                )
                continue
            events.append(
                Event(
                    at=int(row["created_at"]),
                    actor=maker,
                    actor_name=maker_name,
                    kind="shared",
                    pieces=say.shared_with(
                        by_of(maker, maker_name),
                        granted_to(row),
                        pane.file,
                        share=shared,
                        group=bool(row["to_group"]),
                    ),
                )
            )
    return events


async def _folded(
    pane: _Pane, events: list[Event], told: list[Event], added: Row, kept: int
) -> list[Event]:
    database, viewer = pane.database, pane.viewer
    here, pressers = pane.here, pane.pressers
    events.extend(
        await _unread_sources(
            database,
            viewer,
            pane.file,
            here=here,
            hides_recorded=any(one.kind in ("hidden", "revealed") for one in told),
            filed_by_watermark=any(
                one.kind == "filed" and one.via == "watermark" for one in events
            ),
            arrived=(int(added["added_at"]), added["original_filename"]),
            pressers=pressers,
        )
    )
    events = one_line_per_kept(events)
    events = one_line_per_face_answer(events)
    events = _said_by(
        _one_line_per_download(_one_line_per_act(_one_line_per_face_act(events))), pane.file
    )
    events = _one_processed_line(events, pane.file)
    events.extend(_pressed_fingerprints(one, pressers, pane.file) for one in told)
    events.extend(press_lines(pressers, pane.file))
    events = ordered(events)
    return events[-kept:]


_FINGERPRINTED = f"{LEDGER_SAID}scanned"


def _pressed_fingerprints(event: Event, pressers: Pressers, file: Piece) -> Event:
    if event.kind != "scanned" or event.actor is not Actor.SIFT:
        return event
    actor, actor_name, by = by_pressed(pressers.of(_FINGERPRINTED, event.at))
    if by is None:
        return event
    empty = say.text_of(event.pieces) == say.text_of(say.nothing_to_fingerprint(SIFT, file))
    return replace(
        event,
        actor=actor,
        actor_name=actor_name,
        pieces=say.fingerprinted_by(by, file, empty=empty),
    )
