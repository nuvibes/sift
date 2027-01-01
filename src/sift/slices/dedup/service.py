# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Literal, Protocol

from sift.kernel.access import Viewer
from sift.kernel.access.history_events import names_now
from sift.kernel.access.history_sources import folder_ids
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now, telling
from sift.kernel.content.duplicate_groups import KeptGroupings
from sift.kernel.content.duplicates import (
    Copy,
    DuplicateReads,
    Fingerprint,
    Place,
    Redundancy,
    RedundantTotals,
)
from sift.kernel.db import Connection, Database, Row, in_clause, sole_row
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.memo import MarkedMemo
from sift.kernel.refused import Answered
from sift.kernel.sizes import size_said
from sift.kernel.sql_splice import splice
from sift.kernel.threads import in_turn
from sift.kernel.vocabulary import Subject
from sift.kernel.wiring import Part
from sift.kernel.workbench import Recorder
from sift.slices.dedup.dials import _DIALS_SHOW as _DIALS_SHOW
from sift.slices.dedup.dials import DEFAULT_RULE as DEFAULT_RULE
from sift.slices.dedup.dials import KEEP_KEY as KEEP_KEY
from sift.slices.dedup.dials import LEVEL_KEY as LEVEL_KEY
from sift.slices.dedup.dials import MAX_DURATION_GAP_KEY as MAX_DURATION_GAP_KEY
from sift.slices.dedup.dials import RULE_LABELS as RULE_LABELS
from sift.slices.dedup.dials import RULES as RULES
from sift.slices.dedup.dials import Dials as Dials
from sift.slices.dedup.dials import _filter_params as _filter_params
from sift.slices.dedup.dials import bound_rule as bound_rule
from sift.slices.dedup.dials import duration_gap_from as duration_gap_from
from sift.slices.dedup.dials import level_from as level_from
from sift.slices.dedup.dials import read_dials as read_dials
from sift.slices.dedup.dials import rule_from as rule_from
from sift.slices.dedup.grouping import (
    DEFAULT_MAX_GROUP,
    Group,
    PairRow,
    group_pairs,
)
from sift.slices.dedup.index import WHOLE_EVERY, KeptIndex
from sift.slices.dedup.matcher import (
    Matcher,
    Pair,
)
from sift.slices.dedup.placed import Placed
from sift.slices.dedup.schema import MARK_TRIGGERS, missing_triggers
from sift.slices.dedup.service_carrying import CARRY_QUEUE as CARRY_QUEUE
from sift.slices.dedup.service_carrying import CarryingMixin
from sift.slices.dedup.service_carrying import CarryOffer as CarryOffer

if TYPE_CHECKING:
    from sift.slices.dedup.changes import PairChanges

log = get_logger(__name__)

WORKBENCH_QUEUE = "duplicates"

RECLAIM_QUEUE = "copies"

DELETED_FROM_DISK = " was deleted from your disk."

Method = Literal["phash", "videohash", "video_phash"]
Status = Literal["pending", "confirmed", "dismissed"]
Verdict = Literal["confirmed", "dismissed"]


class DedupError(Answered, ValueError):
    status = 409


class NotFound(DedupError):
    status = 404


class NotAllowed(DedupError):
    status = 403


class RemovalRefused(DedupError):
    pass


class KeptNotThere(DedupError):
    pass


class HeldOpen(RemovalRefused):
    pass


class Remover(Protocol):
    async def is_there(self, asset_id: str) -> bool: ...

    async def remove(
        self,
        asset_id: str,
        *,
        mode: Literal["sift", "disk"],
        actor: Viewer,
        location_id: str | None = None,
        waits: bool = True,
    ) -> None: ...

    async def remove_held(
        self,
        asset_ids: Sequence[str],
        *,
        actor: Viewer,
        may_go: Callable[[str], Awaitable[bool]],
    ) -> list[str]: ...


@dataclass(frozen=True, slots=True)
class DuplicatePlan:
    compared: int
    pairs: tuple[Pair, ...]


@dataclass(frozen=True, slots=True)
class Candidate:
    id: str
    asset_a: str
    asset_b: str
    method: Method
    distance: int
    status: Status
    created_at: int
    duration_gap_ms: int | None = None


@dataclass(frozen=True, slots=True)
class Settled:
    ids: tuple[str, ...]
    kept: str
    removed: tuple[str, ...]
    refused: tuple[str, ...]
    copies: int = 0


@dataclass(slots=True)
class _Settling:
    group: Group
    keep: str
    names: Mapping[str, str]
    copies: Mapping[str, int]
    removed: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)


FILED_PER_WRITE = 250

_RECORDED_PAIRS = "SELECT asset_a, asset_b, method FROM dedup_candidates"

_FINGERPRINT_CHANGES = """
SELECT (SELECT changes FROM dedup_fingerprint_marks WHERE id = 1) AS changes,
       (SELECT json_group_array(name) FROM sqlite_master
         WHERE type = 'trigger' AND tbl_name = 'assets'
           AND name IN (SELECT value FROM json_each(?))) AS present
"""

_INSERT_CANDIDATE = """
INSERT INTO dedup_candidates
       (id, asset_a, asset_b, method, distance, duration_gap_ms, status, created_at)
VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
ON CONFLICT(asset_a, asset_b, method) DO NOTHING
"""

_INSERT_SETTLED = """
INSERT INTO dedup_candidates
       (id, asset_a, asset_b, method, distance, duration_gap_ms, status, created_at)
VALUES (?, ?, ?, ?, NULL, NULL, 'dismissed', ?)
ON CONFLICT(asset_a, asset_b, method) DO NOTHING
"""

_PENDING = splice(
    """
SELECT id, asset_a, asset_b, method, distance, duration_gap_ms, status, created_at
  FROM dedup_candidates
 WHERE status = 'pending'
   AND {{DIALS_SHOW}}
   AND (:after_distance IS NULL OR (distance, id) > (:after_distance, :after_id))
 ORDER BY distance, id
 LIMIT :limit
""",
    DIALS_SHOW=_DIALS_SHOW,
)

_PENDING_ALL = splice(
    """
SELECT id, asset_a, asset_b, method, distance
  FROM dedup_candidates
 WHERE status = 'pending'
   AND {{DIALS_SHOW}}
 ORDER BY distance, id
""",
    DIALS_SHOW=_DIALS_SHOW,
)

_PENDING_HELD = "SELECT n FROM dedup_pending WHERE id = 1"


async def _pending(connection: Connection) -> int:
    rows = list(await connection.execute_fetchall(_PENDING_HELD))
    return int(rows[0][0])


_CANDIDATE = """
SELECT id, asset_a, asset_b, method, distance, duration_gap_ms, status, created_at
  FROM dedup_candidates
 WHERE id = ?
"""

_SETTLE = "UPDATE dedup_candidates SET status = ? WHERE id = ?"

_DISMISS_GROUP = """
UPDATE dedup_candidates
   SET status = 'dismissed'
 WHERE status = 'pending'
   AND id IN (?*)
"""

_PENDING_AMONG = """
SELECT COUNT(*) AS back
  FROM dedup_candidates
 WHERE status = 'pending'
   AND id IN (?*)
"""


NAMED_IN_A_TITLE = 3

_UNDISMISS_GROUP = """
UPDATE dedup_candidates
   SET status = 'pending'
 WHERE status = 'dismissed'
   AND id IN (?*)
"""


class DedupService(CarryingMixin):
    def __init__(
        self,
        database: Database,
        reads: DuplicateReads,
        remover: Remover,
        *,
        clock: Callable[[], float] = time.time,
        recorder: Recorder | None = None,
    ) -> None:
        self._db = database
        self._reads = reads
        self._remover = remover
        self._clock = clock
        self._recorder = recorder
        self._groups: MarkedMemo[list[Group]] = MarkedMemo()
        self._moved = 0
        self._asked: Dials | None = None
        self._kept = KeptGroupings(database)
        self._placed = Placed(database, reads)
        self._listed: PairChanges | None = None
        self.index = KeptIndex(database, reads)

    def _now(self) -> int:
        return int(self._clock())

    @property
    def _changes(self) -> PairChanges:
        if self._listed is None:
            from sift.slices.dedup.changes import PairChanges

            self._listed = PairChanges(self._db)
        return self._listed

    async def scan(self, *, whole: bool = False) -> int:
        taken = await self.index.changed()
        top = None if whole else await self.index.indexed()
        if top is None or len(taken) * WHOLE_EVERY > top:
            fingerprints = await self._reads.fingerprints()
            pairs: Sequence[Pair] = (await self._planned(fingerprints)).pairs
            filed = await self._file_all(pairs)
            await self.index.rebuild(fingerprints, taken)
            compared = len(fingerprints)
        else:
            pairs, edits = await self.index.compare(taken, top=top)
            filed = await self._file_all(pairs)
            await self.index.keep(edits)
            compared = len(taken)
        if filed and self._asked is not None:
            await self.groups(self._asked)
        log.info("dedup.filed", assets=compared, pairs=len(pairs), filed=filed)
        return filed

    async def _file_all(self, pairs: Sequence[Pair]) -> int:
        filed = 0
        for start in range(0, len(pairs), FILED_PER_WRITE):
            filed += await self._file(pairs[start : start + FILED_PER_WRITE])
        return filed

    async def fingerprint_changes(self) -> int:
        triggers = json.dumps(MARK_TRIGGERS)
        row = sole_row(await self._db.fetch_one(_FINGERPRINT_CHANGES, (triggers,)))
        missing = missing_triggers(row["present"])
        if missing:
            await self.index.restore(missing)
            row = sole_row(await self._db.fetch_one(_FINGERPRINT_CHANGES, (triggers,)))
        return int(row["changes"] or 0)

    async def plan(self) -> DuplicatePlan:
        return await self._planned(await self._reads.fingerprints())

    async def _planned(self, fingerprints: Sequence[Fingerprint]) -> DuplicatePlan:
        matcher = Matcher()
        pairs = await in_turn(matcher.find, fingerprints)
        recorded = await self._db.fetch_all(_RECORDED_PAIRS)
        fresh = await in_turn(_unrecorded, pairs, recorded)
        log.info(
            "dedup.scanned",
            assets=len(fingerprints),
            comparisons=matcher.comparisons,
            pairs=len(pairs),
            fresh=len(fresh),
        )
        return DuplicatePlan(compared=len(fingerprints), pairs=fresh)

    async def _file(self, pairs: Sequence[Pair]) -> int:
        now = self._now()
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            before = await _pending(connection)
            await connection.executemany(
                _INSERT_CANDIDATE,
                [
                    (
                        new_id(),
                        pair.asset_a,
                        pair.asset_b,
                        pair.method,
                        pair.distance,
                        pair.duration_gap_ms,
                        now,
                    )
                    for pair in pairs
                ],
            )
            filed = await _pending(connection) - before
        if filed:
            self._moved += 1
        return filed

    async def groups(self, dials: Dials) -> list[Group]:
        self._asked = dials
        mark = await self._changes.mark()
        at = f"{self._moved}:{mark}"
        every = await self._groups.get(
            (dials.level.value, dials.max_duration_gap_ms, dials.rule),
            at,
            lambda: self._kept_or_grouped(dials, mark),
        )
        return await self._placed.groups(every, dials, at)

    async def _kept_or_grouped(self, dials: Dials, mark: int) -> list[Group]:
        key = f"{dials.level.value}:{dials.max_duration_gap_ms}:{dials.rule}:furthest"
        held = await self._kept.held(key, Group, partial(self._changes.changed, dials))
        if held is not None:
            return held
        made = await self._grouped(dials)
        await self._kept.keep(key, made, mark)
        await self._changes.let_go(mark)
        return made

    async def _grouped(self, dials: Dials) -> list[Group]:
        rows = await self._db.sweep_all(
            _PENDING_ALL,
            _filter_params(dials.level, dials.max_duration_gap_ms),
            what="near-duplicate pairs",
        )
        pairs = [
            PairRow(
                id=row["id"],
                asset_a=row["asset_a"],
                asset_b=row["asset_b"],
                method=row["method"],
                distance=row["distance"],
            )
            for row in rows
        ]
        wanted = sorted({side for pair in pairs for side in (pair.asset_a, pair.asset_b)})
        facts = await self._reads.measures_of(wanted) if wanted else {}
        return await in_turn(
            group_pairs, pairs, facts=facts, rule=dials.rule, cap=DEFAULT_MAX_GROUP
        )

    async def pending_counts(self, dials: Dials) -> tuple[int, int]:
        shown = sum(len(one.pairs) for one in await self.groups(dials))
        left = await self._placed.left(f"{self._moved}:{await self._changes.mark()}")
        (row,) = await self._db.fetch_all(_PENDING_HELD)
        return shown, max(shown, int(row["n"]) - len(left))

    async def places_of(self, asset_ids: Sequence[str]) -> dict[str, Place]:
        return await self._reads.places_of(asset_ids)

    async def awaiting_fingerprint(self) -> int:
        return await self._reads.awaiting_fingerprint()

    async def awaiting_one(self) -> str | None:
        return await self._reads.awaiting_one()

    async def cannot_fingerprint(self) -> int:
        return await self._reads.cannot_fingerprint()

    async def get(self, candidate_id: str) -> Candidate:
        row = await self._db.fetch_one(_CANDIDATE, (candidate_id,))
        if row is None:
            raise NotFound("That pair of files isn't here anymore.")
        return _candidate_from_row(row)

    async def _say(self, sql: str, params: Sequence[object]) -> None:
        await self._db.execute(sql, params)
        self._moved += 1
        announce_now(EVERY_ADMIN, About.LIBRARY)

    async def mark_unrelated(self, first_asset_id: str, second_asset_id: str) -> None:
        if first_asset_id == second_asset_id:
            return
        asset_a, asset_b = sorted((first_asset_id, second_asset_id))
        for method in ("phash", "videohash", "video_phash"):
            await self._say(_INSERT_SETTLED, (new_id(), asset_a, asset_b, method, self._now()))
        log.info("dedup.marked_unrelated", asset_a=asset_a, asset_b=asset_b)

    async def settle_groups(
        self, asked: Sequence[tuple[Group, str]], *, actor: Viewer
    ) -> list[Settled | None]:
        for group, keep in asked:
            if keep not in group.ids:
                raise NotFound("That file isn't in this group.")
            if group.too_big:
                raise NotAllowed(
                    "That group is too large to resolve in one step. Open it and choose which files to delete."
                )

        settled: list[Settled | None] = [None] * len(asked)
        waiting: list[tuple[int, _Settling]] = []
        for at, (group, keep) in enumerate(asked):
            one = await self._first_pass(group, keep, actor)
            if one is not None and one.held:
                waiting.append((at, one))
            elif one is not None:
                settled[at] = await self._settle(one, actor)
        if waiting:
            await self._wait_for_held([one for _at, one in waiting], actor)
        for at, one in waiting:
            settled[at] = await self._settle(one, actor)
        return settled

    async def _first_pass(self, group: Group, keep: str, actor: Viewer) -> _Settling | None:
        if not await self._remover.is_there(keep):
            return None
        places = await self.places_of(group.ids)
        copies = {asset_id: one.copies for asset_id, one in places.items()}
        doing = _Settling(group, keep, await self._names_of(group.ids), copies)
        tried = False
        for one in group.ids:
            if one == keep:
                continue
            try:
                if tried and not await self._remover.is_there(keep):
                    raise KeptNotThere("The copy you want to keep isn't on your disk anymore.")
                tried = True
                await self._remover.remove(one, mode="disk", actor=actor, waits=False)
            except HeldOpen:
                doing.held.append(one)
            except DedupError:
                doing.refused.append(one)
            else:
                doing.removed.append(one)
        return doing

    async def _wait_for_held(self, groups: Sequence[_Settling], actor: Viewer) -> None:
        keeps: dict[str, str] = {}
        for one in groups:
            for asset_id in one.held:
                keeps.setdefault(asset_id, one.keep)

        async def may_go(asset_id: str) -> bool:
            return await self._remover.is_there(keeps[asset_id])

        stayed = set(await self._remover.remove_held(list(keeps), actor=actor, may_go=may_go))
        for one in groups:
            one.removed.extend(each for each in one.held if each not in stayed)
            one.refused.extend(each for each in one.held if each in stayed)

    async def _settle(self, doing: _Settling, actor: Viewer) -> Settled:
        group, names = doing.group, doing.names
        settled = Settled(
            ids=group.ids,
            kept=doing.keep,
            removed=tuple(doing.removed),
            refused=tuple(doing.refused),
            copies=sum(doing.copies.get(one, 0) for one in doing.removed),
        )
        if settled.removed:
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                await self._record_group(
                    connection,
                    ids=settled.ids,
                    kept=settled.kept,
                    removed=settled.removed,
                    refused=settled.refused,
                    pairs=(),
                    copies=settled.copies,
                    actor=actor,
                    names=names,
                )
        log.info(
            "dedup.group.settled",
            files=len(group.ids),
            kept=doing.keep,
            removed=len(settled.removed),
            refused=len(settled.refused),
            actor=actor.id,
        )
        return settled

    async def missing_of(self, group: Group) -> list[str]:
        there = await asyncio.gather(*(self._remover.is_there(one) for one in group.ids))
        return [one for one, found in zip(group.ids, there, strict=True) if not found]

    async def dismiss_group(self, group: Group, *, actor: Viewer) -> str | None:
        if not group.pairs:
            return None
        sql, params = in_clause(_DISMISS_GROUP, list(group.pairs))
        names = await self._names_of(group.ids)
        missing = await self.missing_of(group)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(sql, params)
            decision_id = await self._record_group(
                connection,
                ids=group.ids,
                kept=None,
                removed=(),
                refused=(),
                pairs=group.pairs,
                actor=actor,
                names=names,
                missing=len(missing),
            )
        self._moved += 1
        log.info(
            "dedup.group.dismissed", files=len(group.ids), pairs=len(group.pairs), actor=actor.id
        )
        return decision_id

    async def restore_group(self, candidate_ids: Collection[str]) -> bool:
        if not candidate_ids:
            return False
        wanted = sorted(candidate_ids)
        await self._say(*in_clause(_UNDISMISS_GROUP, wanted))
        counted, params = in_clause(_PENDING_AMONG, wanted)
        row = await self._db.fetch_one(counted, params)
        return row is not None and int(row["back"] or 0) > 0

    async def _names_of(self, ids: Sequence[str]) -> dict[str, str]:
        named = await names_now(self._db, {"asset": list(ids)})
        return {asset_id: name for (_kind, asset_id), name in named.items()}

    async def _record_group(
        self,
        connection: Connection,
        *,
        ids: tuple[str, ...],
        kept: str | None,
        removed: tuple[str, ...],
        refused: tuple[str, ...],
        pairs: tuple[str, ...],
        actor: Viewer,
        names: Mapping[str, str] | None = None,
        copies: int = 0,
        missing: int = 0,
    ) -> str | None:
        if self._recorder is None:
            return None
        called = names or {}
        if not removed:
            title = f"Kept {_named(ids, called)} as separate files"
            detail = kept_as_separate(len(ids), missing)
        else:
            left = ""
            if refused:
                left = (
                    f" Sift couldn't delete {_named(refused, called)}, which"
                    f" {'is' if len(refused) == 1 else 'are'} still in your library."
                )
            title = (
                f"Kept {_named((kept,) if kept else (), called) or 'one file'},"
                f" deleted {_named(removed, called)}"
            )
            detail = f"{deleted_from_group(len(ids), len(removed), copies)}{left}"
        return await self._recorder.record_on(
            connection,
            queue=WORKBENCH_QUEUE,
            user_id=actor.id,
            title=title,
            detail=detail,
            payload=json.dumps(
                {
                    "group": list(ids),
                    "kept": kept,
                    "removed": list(removed),
                    **({"copies": copies} if copies > len(removed) else {}),
                    "candidates": list(pairs),
                }
            ),
            subjects=[Subject(kind="asset", id=one, name=called.get(one)) for one in ids],
        )

    async def unsettle(self, candidate_id: str) -> bool:
        await self._say(
            "UPDATE dedup_candidates SET status = 'pending'"
            " WHERE id = ? AND status IN ('confirmed', 'dismissed')",
            (candidate_id,),
        )
        row = await self._db.fetch_one(
            "SELECT status FROM dedup_candidates WHERE id = ?", (candidate_id,)
        )
        return row is not None and row["status"] == "pending"

    async def reclaim(self, *, limit: int, offset: int) -> list[Redundancy]:
        return await self._reads.redundancies_page(limit=limit, offset=offset)

    async def reclaim_position(self, asset_id: str) -> int | None:
        return await self._reads.redundancy_position(asset_id)

    async def reclaim_totals(self) -> RedundantTotals:
        return await self._reads.redundant_totals()

    async def release(self, asset_id: str, location_id: str, *, actor: Viewer) -> None:
        entry = await self._reads.redundancy_for(asset_id)
        if entry is None:
            raise NotFound("That copy is no longer here.")
        copy = next((one for one in entry.copies if one.location_id == location_id), None)
        if copy is None:
            raise NotFound("That copy isn't here anymore.")

        folder = await self._folder_of(copy)
        await self._remover.remove(asset_id, mode="disk", actor=actor, location_id=location_id)
        log.info("dedup.released", asset_id=asset_id, location_id=location_id, actor=actor.id)
        await self._record_release(entry, copy, folder, actor=actor)

    async def _folder_of(self, copy: Copy) -> Subject | None:
        place = (copy.root_id, copy.rel_path.rpartition("/")[0])
        found = (await folder_ids(self._db, [place])).get(place)
        return None if found is None else Subject(kind="folder", id=found, name=place[1] or None)

    async def _record_release(
        self, entry: Redundancy, copy: Copy, folder: Subject | None, *, actor: Viewer
    ) -> None:
        if self._recorder is None:
            return
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await self._recorder.record_on(
                connection,
                queue=RECLAIM_QUEUE,
                user_id=actor.id,
                title="Deleted an extra copy",
                detail=f"The copy {copy.filename}"
                + _release_left(copy.size_bytes, len(entry.copies) - 1),
                payload=json.dumps(
                    {
                        "asset_id": entry.asset_id,
                        "location_id": copy.location_id,
                        "root_id": copy.root_id,
                        "rel_path": copy.rel_path,
                    }
                ),
                subjects=[Subject(kind="asset", id=entry.asset_id), *([folder] if folder else ())],
            )


def _release_left(freed: int | None, kept: int) -> str:
    size = f" This freed up {size_said(freed)}." if freed else ""
    return (
        f"{DELETED_FROM_DISK}{size} You still have the file in {kept} other "
        f"{'location' if kept == 1 else 'locations'}, with all of the file's details. You can't"
        " undo this."
    )


def _unrecorded(pairs: Sequence[Pair], recorded: Sequence[Row]) -> tuple[Pair, ...]:
    held = {(str(row["asset_a"]), str(row["asset_b"]), str(row["method"])) for row in recorded}
    return tuple(pair for pair in pairs if (pair.asset_a, pair.asset_b, pair.method) not in held)


def _candidate_from_row(row: Row) -> Candidate:
    return Candidate(
        id=row["id"],
        asset_a=row["asset_a"],
        asset_b=row["asset_b"],
        method=row["method"],
        distance=row["distance"],
        duration_gap_ms=row["duration_gap_ms"],
        status=row["status"],
        created_at=row["created_at"],
    )


SERVICE: Part[DedupService] = Part("dedup")


def kept_as_separate(files: int, missing: int) -> str:
    again = "Sift won't suggest the files as duplicates again."
    if missing == 0:
        return f"All {files} files were kept, and {again}"
    if missing == files:
        return f"None of these {files} similar files were on your disk. {again}"
    there = files - missing
    return (
        f"Of {files} similar files, you kept {'one' if there == 1 else there}, and "
        f"{missing} {'was' if missing == 1 else 'were'}n't on your disk. {again}"
    )


def deleted_from_group(files: int, gone: int, copies: int = 0) -> str:
    said = str(gone)
    if copies > gone:
        said = f"{copies:,} copies of {gone} {'file' if gone == 1 else 'files'}"
    return f"Of {files} similar files, you kept one and permanently deleted {said} from your disk."


def _named(ids: Sequence[str], names: Mapping[str, str]) -> str:
    said = [names.get(one, "an unnamed file") for one in ids]
    if len(said) > NAMED_IN_A_TITLE:
        rest = len(said) - NAMED_IN_A_TITLE
        said = [*said[:NAMED_IN_A_TITLE], f"{rest} more"]
    if len(said) < 2:
        return "".join(said)
    return f"{', '.join(said[:-1])} and {said[-1]}"
