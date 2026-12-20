# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking things back: faces removed, refused or filed off a person, and the reconciling of a
file's People with its faces after any of them."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from pathlib import Path

from sift.kernel.access import (
    ObjectType,
    bump_stamps_for_object,
    clear_refusal_on,
    refuse_person_on,
)
from sift.kernel.audience import EVERY_ADMIN, NOBODY
from sift.kernel.changes import About, announce, who_may_see_a_file
from sift.kernel.db import Connection, Row, in_clause
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS, PRESS_MOST_PAGE, PagePacer
from sift.kernel.ids import new_id
from sift.slices.faces import recognize
from sift.slices.faces.models import (
    Vector,
)
from sift.slices.faces.schema_kept import FILED_BY_A_PASS
from sift.slices.faces.store_pictures import (
    _remove_pictures,
)
from sift.slices.faces.store_records import (
    _NAMES_THE_FILE,
    _PILES_PER_READ,
    _RETIRE_STARTERS,
    FiledFace,
    FiledOff,
    _track,
    now_ms,
)
from sift.slices.faces.store_tracks import TracksStore

#: Files the first write of a No, or of its Undo, reaches: each costs the writer about 1.5 ms.
#: Later writes are sized by `PagePacer`.
FILED_FIRST = 100

#: Writes a No's receipt in the write of each page it takes off: every row so far, and the page's.
OnPage = Callable[[Connection, Sequence[FiledOff], Sequence[FiledOff]], Awaitable[None]]

#: The kept disagreements for one model with their faces, in the tab's order. `?` bounds them.
_KEPT_FILED = """
SELECT t.*, d.person_id AS filed_person_id, d.source AS filed_source
  FROM face_disagreements AS d
  JOIN face_tracks AS t ON t.id = d.track_id
 WHERE d.recognizer = ?
 ORDER BY d.track_id, d.person_id
 LIMIT ?
"""

#: Who each of some faces was refused as: one seek of the refusals' key a face.
_REJECTIONS_OF = (
    "SELECT r.track_id AS track_id, r.person_id AS person_id FROM json_each(?) AS t"
    " CROSS JOIN face_rejections AS r ON r.track_id = t.value"
)

#: `_KEPT_FILED` about one person, by `ix_face_disagreements_person`, in the same order.
_KEPT_FILED_OF = """
SELECT t.*, d.person_id AS filed_person_id, d.source AS filed_source
  FROM face_disagreements AS d
  JOIN face_tracks AS t ON t.id = d.track_id
 WHERE d.person_id = ? AND d.recognizer = ?
 ORDER BY d.track_id
"""


class RemovalsStore(TracksStore):
    """Taking things back, and a file's People reconciled with its faces after."""

    #: The words `asset_people.source` carries for a name a PASS of Sift's own put on a file: its
    #: own tuple, since `vocabulary.MADE_VIAS` spells the stash-box `stash`. `handle` (somebody
    #: joined a username by hand) and NULL (a person's hand or this slice) are left out.
    FILED_BY_A_PASS = FILED_BY_A_PASS

    async def filed_but_unrecognised(
        self, recognizer: str, *, most: int | None = None, person_id: str | None = None
    ) -> list[FiledFace]:
        """Files a pass filed under somebody whose ONE face is named as somebody ELSE.

        Named means Sift recognized it (`MATCHED`) or somebody confirmed it (`CONFIRMED`) as a
        different person: that is evidence against the filing. A face that matches nobody is not,
        since a covered or poorly lit face matches nobody whoever it is, and a question is not a
        name. **Exactly one face**: with two, the other may be her. Narrowed on the RECOGNIZER,
        since another model's names were made against other numbers. A face already refused for
        her is left out. Every row unless `most` bounds it, so a count of them is the true one;
        named a person, only the rows about her, whatever `most` says.
        """
        # Kept per file by the writers of every table the rule reads (`schema_kept`).
        rows = await (
            self._db.fetch_all(_KEPT_FILED, (recognizer, -1 if most is None else most))
            if person_id is None
            else self._db.fetch_all(_KEPT_FILED_OF, (person_id, recognizer))
        )
        return [
            FiledFace(
                track=_track(row),
                person_id=str(row["filed_person_id"]),
                source=str(row["filed_source"]),
            )
            for row in rows
        ]

    async def take_filed_off(
        self,
        person_id: str,
        asset_ids: Sequence[str],
        taken: list[FiledOff] | None = None,
        *,
        receipt: OnPage | None = None,
    ) -> list[FiledOff]:
        """Take a person off files a PASS filed her under, and remember that somebody did.

        Only a pass's filing (`FILED_BY_A_PASS`). Each row is remembered as refused in the same
        transaction (`refuse_person_on`), or a folder read again would put her straight back.
        Answers the rows as they were, for an Undo (`put_filed_back`). A paced page of files a
        write: each file taken off stays refused, so a stop between two writes leaves no half,
        and `taken` holds the rows of every write that landed. `receipt` writes the caller's
        receipt of every row so far in each page's own write, so no row is off without one.
        """
        wanted = list(dict.fromkeys(asset_ids))
        taken = [] if taken is None else taken
        now = int(time.time())
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        done = 0
        while done < len(wanted):
            if done:
                await asyncio.sleep(pacer.pause)
            page = wanted[done : done + pacer.size]
            done += len(page)
            began = time.monotonic()
            taken += await self._take_page_off(person_id, page, now, receipt=receipt, before=taken)
            pacer.held((time.monotonic() - began) * 1000)
        return taken

    async def _take_page_off(
        self,
        person_id: str,
        page: Sequence[str],
        now: int,
        *,
        receipt: OnPage | None,
        before: Sequence[FiledOff],
    ) -> list[FiledOff]:
        """One write of `take_filed_off`, its receipt in it."""
        taken: list[FiledOff] = []
        async with self._db.write() as connection:
            for start in range(0, len(page), _PILES_PER_READ):
                sql, _ = in_clause(
                    "SELECT asset_id, source, decided_at, box_id FROM asset_people "
                    "WHERE person_id = ? AND asset_id IN (?*) ORDER BY asset_id",
                    page[start : start + _PILES_PER_READ],
                )
                rows = await connection.execute_fetchall(
                    sql, (person_id, *page[start : start + _PILES_PER_READ])
                )
                for row in rows:
                    source = row["source"]
                    if source not in self.FILED_BY_A_PASS:
                        continue
                    asset_id = str(row["asset_id"])
                    await connection.execute(
                        "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?",
                        (asset_id, person_id),
                    )
                    await refuse_person_on(
                        connection, asset_id=asset_id, person_id=person_id, now=now
                    )
                    decided = row["decided_at"]
                    box = row["box_id"]
                    taken.append(
                        FiledOff(
                            asset_id=asset_id,
                            source=str(source),
                            decided_at=None if decided is None else int(decided),
                            box_id=None if box is None else str(box),
                        )
                    )
            if taken:
                # A person is what a share or a hide is attached to, so who is on a file moves
                # what somebody may see. In the same transaction, as every filing does.
                told = await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
                announce(told | await who_may_see_a_file(connection), About.LIBRARY)
                if receipt is not None:
                    await receipt(connection, [*before, *taken], taken)
        return taken

    async def put_filed_back(self, person_id: str, rows: Sequence[FiledOff]) -> list[str]:
        """Put back what `take_filed_off` took, each row as it was. Answers the files it reached.

        A file somebody has since put her on again keeps the row it has now (`DO NOTHING`): the
        later answer stands. The refusal written beside each row goes, since the decision it
        remembered is the one being taken back. A paced page of rows a write.
        """
        back: list[str] = []
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        done = 0
        while done < len(rows):
            if done:
                await asyncio.sleep(pacer.pause)
            page = rows[done : done + pacer.size]
            done += len(page)
            began = time.monotonic()
            back += await self._put_page_back(person_id, page)
            pacer.held((time.monotonic() - began) * 1000)
        return back

    async def _put_page_back(self, person_id: str, page: Sequence[FiledOff]) -> list[str]:
        """One write of `put_filed_back`."""
        back: list[str] = []
        async with self._db.write() as connection:
            for row in page:
                cursor = await connection.execute(
                    "INSERT INTO asset_people (asset_id, person_id, source, decided_at, box_id) "
                    # An existence guard on the file, not a read of it: nothing of the row comes back.
                    "SELECT ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM assets WHERE id = ?) "  # nosemgrep: sift-no-asset-sql-outside-kernel
                    "ON CONFLICT(asset_id, person_id) DO NOTHING",
                    (
                        row.asset_id,
                        person_id,
                        row.source,
                        row.decided_at,
                        row.box_id,
                        row.asset_id,
                    ),
                )
                await clear_refusal_on(connection, asset_id=row.asset_id, person_id=person_id)
                if cursor.rowcount > 0:
                    back.append(row.asset_id)
            if back:
                told = await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
                announce(told | await who_may_see_a_file(connection), About.LIBRARY)
        return back

    # --- faces somebody removed --------------------------------------------------------------

    async def remove_faces(self, track_ids: Sequence[str]) -> int:
        """Take these appearances away, and remember enough that a rescan does not raise them again:
        one description per appearance (its best), its file and what its quality measured. The
        pictures go too. Returns how many appearances went. A paced page of faces a write: each
        one that goes is remembered in the same write, so a stop between two leaves no half."""
        wanted = list(dict.fromkeys(track_ids))
        stamp = now_ms()
        pictures: list[Path] = []
        removed = done = 0
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        try:
            while done < len(wanted):
                if done:
                    await asyncio.sleep(pacer.pause)
                page = wanted[done : done + pacer.size]
                done += len(page)
                began = time.monotonic()
                went, theirs = await self._remove_page(page, stamp)
                # Only a page that landed: a write rolled back keeps its faces, and their pictures.
                removed += went
                pictures += theirs
                pacer.held((time.monotonic() - began) * 1000)
        finally:
            await asyncio.to_thread(_remove_pictures, pictures)
        return removed

    async def _remove_page(self, track_ids: list[str], stamp: int) -> tuple[int, list[Path]]:
        """One write of `remove_faces`: how many went, and their pictures, to remove after."""
        pictures: list[Path] = []
        async with self._db.write() as connection:
            sql, params = in_clause(
                "SELECT t.id AS track_id, t.asset_id AS asset_id, d.embedding AS embedding, "
                "d.quality AS quality, d.pixels AS pixels, d.sharpness AS sharpness, "
                "d.frontality AS frontality, d.crop_path AS crop_path, "
                # The recognizer is read from the scan, not a loaded model: removing a face must not
                # need the models, which may have been removed.
                "COALESCE(s.recognizer, '') AS recognizer "
                "FROM face_tracks AS t JOIN face_detections AS d ON d.track_id = t.id "
                "LEFT JOIN face_scans AS s ON s.asset_id = t.asset_id "
                "WHERE t.id IN (?*) ORDER BY t.id, d.quality DESC, d.id",
                track_ids,
            )
            rows = list(await connection.execute_fetchall(sql, params))

            seen: set[str] = set()
            stored: list[str] = []
            for row in rows:
                track_id = str(row["track_id"])
                # Held as written and turned into real paths once, below. Resolving here would ask
                # the disk a question per row while the write connection is held.
                stored.append(str(row["crop_path"]))
                pictures.append(self.cover_path(track_id))
                if track_id in seen:
                    continue
                seen.add(track_id)
                await connection.execute(
                    "INSERT INTO face_removals (id, asset_id, embedding, recognizer, quality, "
                    "pixels, sharpness, frontality, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        new_id(),
                        str(row["asset_id"]),
                        bytes(row["embedding"]),
                        str(row["recognizer"]),
                        row["quality"],
                        row["pixels"],
                        row["sharpness"],
                        row["frontality"],
                        stamp,
                    ),
                )

            # Resolved inside the transaction, so `resolve` refusing a path can abandon the delete.
            pictures.extend(await asyncio.to_thread(self._resolve_all, stored))

            gone, params = in_clause("DELETE FROM face_tracks WHERE id IN (?*)", track_ids)
            cursor = await connection.execute(gone, params)
            # Faces > Groups and a file's faces on every admin's other tabs lose these faces.
            announce(EVERY_ADMIN, About.LIBRARY)
        return max(cursor.rowcount, 0), pictures

    async def assets_of(self, track_ids: Sequence[str]) -> list[str]:
        """Which files these appearances are in, each once: asked before a removal, whose rows
        answer it."""
        if not track_ids:
            return []
        sql, params = in_clause(
            "SELECT DISTINCT asset_id FROM face_tracks WHERE id IN (?*)", list(track_ids)
        )
        rows = await self._db.fetch_all(sql, params)
        return [str(row["asset_id"]) for row in rows]

    async def removals_for(self, asset_id: str, recognizer: str) -> list[Vector]:
        """The descriptions of the faces removed from one file, by the model named.

        Per file: two people can look alike within any useful threshold. Per model: a removal is a
        description with no picture to measure again, so a face removed under one model can come
        back after a model change and must be removed again.
        """
        rows = await self._db.fetch_all(
            "SELECT embedding FROM face_removals WHERE asset_id = ? AND recognizer = ?",
            (asset_id, recognizer),
        )
        return [recognize.unpack(bytes(row["embedding"])) for row in rows]

    async def removal_measurements(
        self,
    ) -> list[tuple[float, int | None, float | None, float | None]]:
        """What every removed face measured: its score and the three it came from. Evidence for a
        person placing the quality bar; nothing decides anything on it."""
        rows = await self._db.fetch_all(
            "SELECT quality, pixels, sharpness, frontality FROM face_removals ORDER BY quality", ()
        )
        return [
            (
                float(row["quality"]),
                None if row["pixels"] is None else int(row["pixels"]),
                None if row["sharpness"] is None else float(row["sharpness"]),
                None if row["frontality"] is None else float(row["frontality"]),
            )
            for row in rows
        ]

    # --- what a person decided -------------------------------------------------------------

    async def reject(self, track_id: str, person_id: str) -> bool:
        """Record that this face is not that person, and take the attribution off if it was there.

        Never expires. A face no longer there (a file deleted under an open screen) is not
        recorded and not an error.
        """
        if await self.track(track_id) is None:
            return False
        when = now_ms()
        # One transaction for the refusal, its memory and the name coming off.
        async with self._db.write() as connection:
            written = list(
                await connection.execute_fetchall(
                    "INSERT INTO face_rejections (track_id, person_id, created_at) "
                    "VALUES (?, ?, ?) ON CONFLICT(track_id, person_id) DO NOTHING RETURNING track_id",
                    (track_id, person_id, when),
                )
            )
            # REMEMBERED BY DESCRIPTION, as a name is (`remember_confirmation`), so a rescan puts it
            # back; only a refusal this press wrote, or one decision would hold two memories.
            if written:
                faces = list(
                    await connection.execute_fetchall(
                        "SELECT t.asset_id AS asset_id, d.embedding AS embedding "
                        "FROM face_tracks AS t JOIN face_detections AS d ON d.track_id = t.id "
                        "WHERE t.id = ? ORDER BY d.quality DESC, d.id LIMIT 1",
                        (track_id,),
                    )
                )
                if faces:
                    asset_id = str(faces[0]["asset_id"])
                    await connection.execute(
                        "INSERT INTO face_rejected "
                        "(id, asset_id, person_id, embedding, recognizer, created_at) "
                        "VALUES (?, ?, ?, ?, "
                        "(SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?), ?)",
                        (
                            new_id(),
                            asset_id,
                            person_id,
                            bytes(faces[0]["embedding"]),
                            asset_id,
                            when,
                        ),
                    )
            await connection.execute(
                "UPDATE face_tracks SET person_id = NULL, confidence = NULL, attribution = NULL "
                "WHERE id = ? AND person_id = ?",
                (track_id, person_id),
            )
            # A "no" about somebody Sift knew only by STARTERS retires them in this transaction: the
            # question came from those pictures, linked on a name. Only a refusal written now.
            if written:
                await connection.execute(_RETIRE_STARTERS, (when, person_id))
            # The question this answered leaves Faces on every admin's other tabs, named or not.
            announce(EVERY_ADMIN, About.LIBRARY)
        return True

    async def rejections_for(self, asset_id: str) -> list[tuple[str, int, Vector]]:
        """Who each face in this file was refused as, by description: the person, when, the face;
        only this model's descriptions, as `confirmations_for` explains."""
        rows = await self._db.fetch_all(
            "SELECT person_id, created_at, embedding FROM face_rejected "
            "WHERE asset_id = ? AND recognizer = (SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?)",
            (asset_id, asset_id),
        )
        return [
            (
                str(row["person_id"]),
                int(row["created_at"]),
                recognize.unpack(bytes(row["embedding"])),
            )
            for row in rows
        ]

    async def reject_again(self, track_id: str, person_id: str, created_at: int) -> bool:
        """Put a remembered refusal back on a freshly found face. True when it was not there.

        The refusal alone; the name is not touched. Carries the moment it was first made, so a
        history does not count it again on the day of the scan.
        """
        async with self._db.write() as connection:
            written = list(
                await connection.execute_fetchall(
                    "INSERT INTO face_rejections (track_id, person_id, created_at) "
                    "VALUES (?, ?, ?) ON CONFLICT(track_id, person_id) DO NOTHING RETURNING track_id",
                    (track_id, person_id, created_at),
                )
            )
        return bool(written)

    # --- the names this feature put on a file ------------------------------------------------

    async def reconcile_people(self, asset_id: str) -> tuple[list[str], list[str]]:
        """Make the file's list of People agree with the faces found in it. Reports what changed.

        The one place the feature writes the shared table everything else reads. **A name is only
        taken back if this feature put it there**, recorded as a claim beside the faces when the
        row is created; the insert's own result decides the claim (`DO NOTHING` on a row already
        there means it came from somewhere else). Withdrawn by the pair: the name stays until the
        last face naming her stops. Written through the batched form below.
        """
        return (await self.reconcile_people_of([asset_id]))[asset_id]

    async def reconcile_people_of(
        self, asset_ids: Sequence[str]
    ) -> dict[str, tuple[list[str], list[str]]]:
        """Bring the People on several files into line with their faces, in ONE transaction.

        The batched `reconcile_people`, one turn at the writer and one ring of the change bus at
        the end over everybody who moved. Answers what was added and removed per file, which
        decides whether the search index is told.
        """
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return {}
        believed, claimed = await _named_and_claimed(self._db.fetch_all, wanted)
        async with self._db.write() as connection:
            return await _bring_into_line(connection, wanted, believed, claimed)

    async def reconcile_people_on(
        self, connection: Connection, asset_ids: Sequence[str]
    ) -> dict[str, tuple[list[str], list[str]]]:
        """`reconcile_people_of` inside the caller's write, reading the faces on its connection
        so a naming made earlier in the same write is what the files are brought into line with."""
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return {}
        believed, claimed = await _named_and_claimed(connection.execute_fetchall, wanted)
        return await _bring_into_line(connection, wanted, believed, claimed)

    async def claimed_people(self, asset_id: str) -> list[str]:
        """Which of a file's People this feature put there. For tests and for the audit trail."""
        rows = await self._db.fetch_all(
            "SELECT person_id FROM face_asset_people WHERE asset_id = ? ORDER BY person_id",
            (asset_id,),
        )
        return [str(row["person_id"]) for row in rows]

    async def forget_rejection(self, track_id: str, person_id: str) -> None:
        """Forget that somebody said this face is not that person: for an undo of a bulk refusal
        only, since a refusal never expires. Silent where there is no such row.
        """
        # AND ITS MEMORY, or the refusal comes back at the next scan. Matched against every face of
        # the appearance: a pass since may have found a clearer one than the press remembered.
        async with self._db.write() as connection:
            await connection.execute(
                "DELETE FROM face_rejected WHERE person_id = ? "
                "AND asset_id = (SELECT asset_id FROM face_tracks WHERE id = ?) "
                "AND embedding IN (SELECT embedding FROM face_detections WHERE track_id = ?)",
                (person_id, track_id, track_id),
            )
            await connection.execute(
                "DELETE FROM face_rejections WHERE track_id = ? AND person_id = ?",
                (track_id, person_id),
            )

    async def rejections_of(self, track_ids: Sequence[str]) -> dict[str, set[str]]:
        """`rejections` for some faces only: what a pass over one file asks, one seek a face."""
        rows = await self._db.fetch_all(_REJECTIONS_OF, (json.dumps(list(track_ids)),))
        out: dict[str, set[str]] = {}
        for row in rows:
            out.setdefault(str(row["track_id"]), set()).add(str(row["person_id"]))
        return out

    async def rejections(self) -> dict[str, set[str]]:
        rows = await self._db.sweep_all(
            "SELECT track_id, person_id FROM face_rejections", what="face rejections"
        )
        out: dict[str, set[str]] = {}
        for row in rows:
            out.setdefault(str(row["track_id"]), set()).add(str(row["person_id"]))
        return out


async def _named_and_claimed(
    fetch: Callable[..., Awaitable[Iterable[Row]]], wanted: Sequence[str]
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Per file, who its faces name and whom this feature filed it under, read through `fetch`:
    the reader's, or the connection of the write the answer is for."""
    believed: dict[str, set[str]] = {one: set() for one in wanted}
    claimed: dict[str, set[str]] = {one: set() for one in wanted}
    for start in range(0, len(wanted), _PILES_PER_READ):
        chunk = wanted[start : start + _PILES_PER_READ]
        # Only the faces that NAME somebody. See `NAMES_THE_FILE`. A question leaves the file
        # exactly as it was, and a person whose only face here is a question comes off it.
        faces, params = in_clause(
            "SELECT DISTINCT asset_id, person_id FROM face_tracks "
            "WHERE asset_id IN (?*) AND person_id IS NOT NULL AND attribution IN (?, ?)",
            chunk,
        )
        for row in await fetch(faces, [*params, *_NAMES_THE_FILE]):
            believed[str(row["asset_id"])].add(str(row["person_id"]))
        held, params = in_clause(
            "SELECT asset_id, person_id FROM face_asset_people WHERE asset_id IN (?*)", chunk
        )
        for row in await fetch(held, params):
            claimed[str(row["asset_id"])].add(str(row["person_id"]))
    return believed, claimed


# `decided_at` in SECONDS, as the shared table holds every decision; only the face tables are in
# milliseconds. A person already on the file by hand is not added, so not claimed either. Each
# statement takes a JSON list of `[file, person]` pairs.
_ADD = (
    "INSERT INTO asset_people (asset_id, person_id, decided_at)"
    " SELECT value ->> 0, value ->> 1, ? FROM json_each(?) WHERE true"
    " ON CONFLICT(asset_id, person_id) DO NOTHING RETURNING asset_id, person_id"
)
_CLAIM = (
    "INSERT INTO face_asset_people (asset_id, person_id, created_at)"
    " SELECT value ->> 0, value ->> 1, ? FROM json_each(?) WHERE true"
    " ON CONFLICT(asset_id, person_id) DO NOTHING"
)
_DROP = (
    "DELETE FROM asset_people WHERE (asset_id, person_id) IN"
    " (SELECT value ->> 0, value ->> 1 FROM json_each(?))"
)
_UNCLAIM = (
    "DELETE FROM face_asset_people WHERE (asset_id, person_id) IN"
    " (SELECT value ->> 0, value ->> 1 FROM json_each(?))"
)


async def _bring_into_line(
    connection: Connection,
    wanted: Sequence[str],
    believed: Mapping[str, set[str]],
    claimed: Mapping[str, set[str]],
) -> dict[str, tuple[list[str], list[str]]]:
    """The write half of `reconcile_people_of`: each file's People made to agree with the faces
    that name somebody in it, one statement per step over every file, each person's addresses
    moved once, and every admin told once over everybody who moved."""
    now = now_ms()
    adding = [[one, who] for one in wanted for who in sorted(believed[one] - claimed[one])]
    dropping = [[one, who] for one in wanted for who in sorted(claimed[one] - believed[one])]
    added: dict[str, list[str]] = {one: [] for one in wanted}
    removed: dict[str, list[str]] = {one: [] for one in wanted}
    if adding:
        rows = await connection.execute_fetchall(_ADD, (now // 1000, json.dumps(adding)))
        landed = sorted((str(row[0]), str(row[1])) for row in rows)
        for asset_id, person_id in landed:
            added[asset_id].append(person_id)
        if landed:
            await connection.execute(_CLAIM, (now, json.dumps(landed)))
    if dropping:
        await connection.execute(_DROP, (json.dumps(dropping),))
        await connection.execute(_UNCLAIM, (json.dumps(dropping),))
        for asset_id, person_id in dropping:
            removed[asset_id].append(person_id)
    moved = NOBODY
    for person_id in sorted(
        {who for names in (*added.values(), *removed.values()) for who in names}
    ):
        moved |= await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
    # Once, over everybody who moved, in the transaction: who is on a file moves what
    # somebody may see.
    announce(moved | await who_may_see_a_file(connection), About.LIBRARY)
    return {one: (added[one], removed[one]) for one in wanted}
