# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading the faces a pass kept, and writing who each one is: the answers, the questions
Sift asks, and the counts the People pages draw."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Collection, Sequence
from typing import Any

from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.changes import About, announce, who_may_see_this_thing
from sift.kernel.db import Connection, Database, Row, in_clause, point_read
from sift.kernel.ledger import Actor, record_event
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import (
    Subject,
)
from sift.slices.faces import recognize
from sift.slices.faces.models import (
    AskedBy,
    Attribution,
    NamedBy,
    Unnamed,
    Vector,
)
from sift.slices.faces.schema import FACE_BAND_KIND, FACE_BAND_SEPARATOR
from sift.slices.faces.store_pictures import (
    PicturesStore,
)
from sift.slices.faces.store_records import (
    _NAMES_THE_FILE,
    SOURCE_STASH_BOX,
    Asked,
    PersonFace,
    Ruling,
    SiftNamed,
    Stamp,
    Standing,
    StoredFace,
    StoredTrack,
    _asker,
    _face,
    _giver,
    _Moment,
    _track,
    clearest,
    named_by_of,
    now_ms,
)

#: The faces a removal from files would un-name, counted by file; `+person_id` as in
#: `names_on_files._FORGET_CONFIRMED`.
_FACES_NAMING = (
    "SELECT asset_id, COUNT(*) AS faces FROM face_tracks"
    " WHERE asset_id IN (SELECT value FROM json_each(?)) AND +person_id = ?"
    " AND attribution IN (?, ?) GROUP BY asset_id"
)


def _unnamed_block(rows: Sequence[Any]) -> Unnamed:
    """The rows of `UNATTRIBUTED` as one block, a row of numbers per face in the read's order."""
    return Unnamed(
        track_ids=[str(row["track_id"]) for row in rows],
        asset_ids=[str(row["asset_id"]) for row in rows],
        vectors=recognize.unpack_rows([bytes(row["embedding"]) for row in rows]),
    )


#: A page of the names Sift gave by face id; the group's middle only where this model wrote it.
_NAMES_SIFT_GAVE = (
    "SELECT t.id AS track_id, t.asset_id AS asset_id, t.person_id AS person_id, "
    "t.confidence AS confidence, t.named_by AS named_by, p.centroid AS middle, "
    "d.embedding AS embedding "
    "FROM face_tracks AS t "
    "JOIN face_scans AS s ON s.asset_id = t.asset_id AND s.recognizer = ? "
    "JOIN face_detections AS d ON d.id = ("
    "  SELECT best.id FROM face_detections AS best "
    "   WHERE best.track_id = t.id "
    "   ORDER BY best.quality DESC, best.id LIMIT 1"
    ") "
    "LEFT JOIN face_piles AS p ON p.id = t.pile_id AND p.recognizer = ? "
    "WHERE t.attribution = ? AND t.named_by IN ('sift', 'group') AND t.person_id IS NOT NULL "
    "AND t.id > ? ORDER BY t.id LIMIT ?"
)


def _sift_named(rows: Sequence[Any]) -> SiftNamed:
    """The rows of `_NAMES_SIFT_GAVE` as one block."""
    return SiftNamed(
        track_ids=[str(row["track_id"]) for row in rows],
        asset_ids=[str(row["asset_id"]) for row in rows],
        people=[str(row["person_id"]) for row in rows],
        confidence=[
            None if row["confidence"] is None else float(row["confidence"]) for row in rows
        ],
        with_group=[row["named_by"] == NamedBy.GROUP.value for row in rows],
        middles=[None if row["middle"] is None else bytes(row["middle"]) for row in rows],
        vectors=recognize.unpack_rows([bytes(row["embedding"]) for row in rows]),
    )


def _questions(rows: Sequence[Any]) -> list[Asked]:
    """The rows of `asked`'s read, one question each."""
    return [
        Asked(
            track_id=str(row["track_id"]),
            asset_id=str(row["asset_id"]),
            person_id=str(row["person_id"]),
            confidence=None if row["confidence"] is None else float(row["confidence"]),
            vector=recognize.unpack(bytes(row["embedding"])),
            asked_by=AskedBy(str(row["asked_by"])),
        )
        for row in rows
    ]


#: THE FACES A STASH-BOX'S ANSWER IS A CLAIM ABOUT, not yet asked (`Store.box_questions`):
#: - **One face, one person**: two faces or two names in a file make choosing a guess.
#: - **Nothing to compare her with**: with a reference this model described, the arithmetic has
#:   judged the face already, and one it did not put to her is a disagreement, never a question.
#: - **Not answered**: refused as her, or set aside with its group.
#: Narrowed on the RECOGNIZER, a partition shared with the Disagreements read. `{{MORE}}` narrows
#: it to some files. Bound as (recognizer, recognizer, [the files], how many).
_BOX_QUESTIONS = (
    "SELECT t.id AS track_id, t.asset_id AS asset_id, ap.person_id AS person_id "
    "FROM asset_people AS ap "
    "JOIN face_scans AS s ON s.asset_id = ap.asset_id AND s.recognizer = ? "
    "JOIN face_tracks AS t ON t.asset_id = ap.asset_id "
    "WHERE ap.source = 'stash_box' AND t.person_id IS NULL "
    "  AND (SELECT COUNT(*) FROM face_tracks AS o WHERE o.asset_id = ap.asset_id) = 1 "
    "  AND (SELECT COUNT(*) FROM asset_people AS b "
    "        WHERE b.asset_id = ap.asset_id AND b.source = 'stash_box') = 1 "
    "  AND NOT EXISTS (SELECT 1 FROM face_references AS r "
    "                   WHERE r.person_id = ap.person_id AND r.recognizer = ? "
    "                     AND (r.origin != 'seed' OR r.retired_at IS NULL)) "
    "  AND NOT EXISTS (SELECT 1 FROM face_rejections AS x "
    "                   WHERE x.track_id = t.id AND x.person_id = ap.person_id) "
    "  AND NOT EXISTS (SELECT 1 FROM face_piles AS p "
    "                   WHERE p.id = t.pile_id AND p.status = 'ignored') "
    "{{MORE}}ORDER BY t.id LIMIT ?"
)


if f"ap.source = '{SOURCE_STASH_BOX}'" not in _BOX_QUESTIONS:  # pragma: no cover (an edit)
    raise RuntimeError("the stash-box questions and the word the box writes disagree")


_BOX_QUESTIONS_ALL = splice(_BOX_QUESTIONS, MORE="")


#: One person's faces in her page's order, read by `ix_face_tracks_person_page` with no sort.
PERSON_FACES = (
    "SELECT id, asset_id, attribution, confidence FROM face_tracks WHERE person_id = ? "
    "ORDER BY attributed_at IS NULL, attributed_at DESC, id DESC"
)
#: One page of them, on the files a viewer may be shown, narrowed to a list of bands or to none.
_PERSON_FACES_SHOWN = (
    "SELECT id, asset_id, attribution, confidence FROM face_tracks AS f "
    "WHERE f.person_id = :person "
    "AND (:bands IS NULL OR COALESCE(f.attribution, '') IN (SELECT value FROM json_each(:bands))) "
    "AND EXISTS (SELECT 1 FROM viewer_assets AS v WHERE v.user_id = :viewer "
    "AND v.asset_id = f.asset_id AND (:reveal = 1 OR v.concealed = 0)) "
    "ORDER BY f.attributed_at IS NULL, f.attributed_at DESC, f.id DESC LIMIT :limit OFFSET :offset"
)


#: Every appearance nobody is attached to, with its file and best description, for one
#: recognizer. One row per appearance, chosen inside the database so the blobs not chosen never
#: leave it: the highest quality, the lowest id on a tie, so two runs over untouched data agree.
UNATTRIBUTED = (
    "SELECT t.id AS track_id, t.asset_id AS asset_id, d.embedding AS embedding "
    "FROM face_tracks AS t "
    "JOIN face_scans AS s ON s.asset_id = t.asset_id AND s.recognizer = ? "
    "JOIN face_detections AS d ON d.id = ("
    "  SELECT best.id FROM face_detections AS best "
    "   WHERE best.track_id = t.id "
    "   ORDER BY best.quality DESC, best.id LIMIT 1"
    ") "
    "WHERE t.person_id IS NULL ORDER BY t.id"
)


#: The same, for some files, whose ids `in_clause` binds between the recognizer and the bound.
_BOX_QUESTIONS_IN = splice(_BOX_QUESTIONS, MORE="  AND ap.asset_id IN (?*) ")


#: One user's face counts, by person and how each face was named. See `face_bands_of`.
_FACE_BANDS_SQL = (
    "SELECT object_id, permitted, concealed FROM {{KEPT}} WHERE user_id = ?1 AND kind = ?2{{ONE}}"
)
_FACE_BANDS_KEPT = kept_counts(
    CountsOf.THING, *FILES, reader="?1", kind=splice("'{{KIND}}'", KIND=FACE_BAND_KIND)
)
_FACE_BANDS = splice(_FACE_BANDS_SQL, KEPT=_FACE_BANDS_KEPT, ONE="")
#: One person's: the keys that start with her id and the separator.
_FACE_BANDS_OF_ONE = splice(
    _FACE_BANDS_SQL, KEPT=_FACE_BANDS_KEPT, ONE=" AND object_id >= ?3 AND object_id < ?4"
)
_PAST_SEPARATOR = chr(ord(FACE_BAND_SEPARATOR) + 1)


def _person_face(row: Row) -> PersonFace:
    return PersonFace(
        track_id=str(row["id"]),
        asset_id=str(row["asset_id"]),
        attribution=Attribution(str(row["attribution"])) if row["attribution"] else None,
        confidence=float(row["confidence"]) if row["confidence"] is not None else None,
    )


async def face_bands_of(
    database: Database, user_id: str, *, revealed: bool, person_id: str | None = None
) -> dict[str, dict[str, int]]:
    """Every person with a face this user may see (or this one), and how many by how each was
    named: person id to band to count, the band an `Attribution` word or empty. One range of one
    user's rows of the stored counts (`FACE_BAND_KIND`). `revealed` says whether concealed files
    come back for this viewer, so a count is of the faces the screen will draw."""
    if person_id is None:
        rows = await database.fetch_all(_FACE_BANDS, (user_id, FACE_BAND_KIND))
    else:
        hers = (person_id + FACE_BAND_SEPARATOR, person_id + _PAST_SEPARATOR)
        rows = await database.fetch_all(_FACE_BANDS_OF_ONE, (user_id, FACE_BAND_KIND, *hers))
    bands: dict[str, dict[str, int]] = {}
    for row in rows:
        shown = int(row["permitted"]) - (0 if revealed else int(row["concealed"]))
        if shown <= 0:
            continue
        who, _sep, band = str(row["object_id"]).partition(FACE_BAND_SEPARATOR)
        bands.setdefault(who, {})[band] = shown
    return bands


#: A page of the faces whose person was deleted, read from `ix_face_tracks_asset` alone: it holds every
#: column asked, so no face's own row is fetched.
_LEFT_BY_A_DELETED_PERSON = (
    "SELECT id FROM face_tracks WHERE person_id IS NULL AND attribution IS NOT NULL LIMIT ?"
)

#: Asked again as it is written: one of them may have been named since the look.
_LET_GO_OF_NOBODY = (
    "UPDATE face_tracks SET attribution = NULL, confidence = NULL, attributed_at = NULL, "
    "named_by = NULL WHERE id IN (?*) AND person_id IS NULL AND attribution IS NOT NULL "
    "RETURNING id"
)


#: The newest few faces of each of several people, in their own page's order: one short range
#: of `ix_face_tracks_person_recent` per person (`attributed_at DESC` puts a NULL last, so the
#: index serves the order). `?` twice for the optional narrowing.
_ATTRIBUTED_HEADS = """
SELECT t.* FROM json_each(?) p
  JOIN face_tracks t ON t.id IN (
       SELECT x.id FROM face_tracks x
        WHERE x.person_id = p.value AND (? IS NULL OR x.attribution = ?)
        ORDER BY x.attributed_at DESC, x.id DESC LIMIT ?)
 ORDER BY t.attributed_at DESC, t.id DESC
"""


#: Several people's faces as one list, newest decision first.
_ATTRIBUTED_PAGE = """
SELECT * FROM face_tracks
 WHERE person_id IN (?*) AND (? IS NULL OR attribution = ?)
 ORDER BY attributed_at DESC, id DESC
 LIMIT ? OFFSET ?
"""


#: One person's matched faces with a confidence, surest first.
_SUREST_MATCHED = """
SELECT * FROM face_tracks
 WHERE person_id = ? AND attribution = 'matched' AND confidence IS NOT NULL
 ORDER BY confidence DESC, id
 LIMIT ? OFFSET ?
"""


#: Several people's matched faces, the surest `?` of each, in one statement for a page of cards.
_SUREST_MATCHED_HEADS = """
SELECT t.* FROM json_each(?) p
  JOIN face_tracks t ON t.id IN (
       SELECT x.id FROM face_tracks x
        WHERE x.person_id = p.value AND x.attribution = 'matched' AND x.confidence IS NOT NULL
        ORDER BY x.confidence DESC, x.id LIMIT ?)
 ORDER BY t.person_id, t.confidence DESC, t.id
"""


# The two reads behind every face picture served, declared point reads so they run on the event
# loop where the machine allows it: a wall of groups asks for hundreds.
_TRACK = point_read("faces.track", "SELECT * FROM face_tracks WHERE id = ?")


_FACES_OF = point_read(
    "faces.faces_of_track",
    "SELECT * FROM face_detections WHERE track_id = ? ORDER BY timestamp_ms",
)


# A crop served: the appearance's file and its clearest face's picture in one seek, by `clearest`'s
# rule (the highest quality, the lower id on a tie), with no description read.
_CROP_OF_TRACK = point_read(
    "faces.crop_of_track",
    "SELECT t.asset_id AS asset_id, ("
    " SELECT d.crop_path FROM face_detections d WHERE d.track_id = t.id"
    " ORDER BY d.quality DESC, d.id ASC LIMIT 1) AS crop_path"
    " FROM face_tracks t WHERE t.id = ?",
)


_ATTRIBUTE = (
    "UPDATE face_tracks SET person_id = ?, confidence = ?, attribution = ?, "
    "asked_by = COALESCE(?, asked_by), named_by = ?, attributed_at = ? WHERE id = ?"
)


def _attributed(
    track_id: str,
    person_id: str | None,
    confidence: float | None,
    attribution: Attribution | None,
    asked_by: AskedBy | None,
    named_by: NamedBy | None,
    when: int | Stamp | None,
) -> tuple[object, ...]:
    return (
        person_id,
        confidence if person_id else None,
        attribution.value if attribution and person_id else None,
        _asker(asked_by, person_id, attribution),
        _giver(named_by, person_id, attribution),
        # Cleared with the rest when the person comes off, so "recognized lately" cannot
        # list an appearance nobody is attached to any more.
        when if person_id else None,
        track_id,
    )


async def put_name_back_on(
    connection: Connection,
    track_id: str,
    person_id: str,
    *,
    confidence: float | None,
    attribution: Attribution,
    named_by: NamedBy | None,
    when: int | Stamp | None,
) -> None:
    """`TracksStore.attribute` for an Undo putting a name back, inside the caller's write."""
    await connection.execute(
        _ATTRIBUTE, _attributed(track_id, person_id, confidence, attribution, None, named_by, when)
    )


class TracksStore(PicturesStore):
    """Reading the faces a pass kept, and writing who each one is."""

    # --- tracks and their faces ------------------------------------------------------------

    async def tracks_of(self, asset_id: str) -> list[StoredTrack]:
        rows = await self._db.fetch_all(
            "SELECT * FROM face_tracks WHERE asset_id = ? ORDER BY started_ms", (asset_id,)
        )
        return [_track(row) for row in rows]

    async def track(self, track_id: str) -> StoredTrack | None:
        row = await self._db.fetch_one(_TRACK, (track_id,))
        return _track(row) if row is not None else None

    async def tracks(self, track_ids: Sequence[str]) -> dict[str, StoredTrack]:
        """Several appearances by id, in one read. Absent means no such row."""
        found: dict[str, StoredTrack] = {}
        wanted = list(dict.fromkeys(track_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            query, bound = in_clause(
                "SELECT * FROM face_tracks WHERE id IN (?*)", wanted[start : start + MAX_PAGE_SIZE]
            )
            for row in await self._db.fetch_all(query, bound):
                found[str(row["id"])] = _track(row)
        return found

    async def faces_naming(self, person_id: str, asset_ids: Sequence[str]) -> dict[str, int]:
        """How many faces in each of these files name one person; a file with none is absent."""
        rows = await self._db.fetch_all(
            _FACES_NAMING, (json.dumps(list(asset_ids)), person_id, *_NAMES_THE_FILE)
        )
        return {str(row["asset_id"]): int(row["faces"]) for row in rows}

    async def crop_of(self, track_id: str) -> tuple[str, str | None] | None:
        """An appearance's file and its clearest face's stored picture, or None for no such row.

        The picture is None for an appearance with no face left."""
        row = await self._db.fetch_one(_CROP_OF_TRACK, (track_id,))
        if row is None:
            return None
        return str(row["asset_id"]), None if row["crop_path"] is None else str(row["crop_path"])

    async def faces_of(self, track_id: str) -> list[StoredFace]:
        rows = await self._db.fetch_all(_FACES_OF, (track_id,))
        return [_face(row) for row in rows]

    async def standing_of(self, asset_id: str) -> list[Standing]:
        """Every appearance this file has now, with its standing and clearest description, read
        by a rescan before it replaces them. One with no faces left is left out."""
        rows = await self._db.fetch_all(
            "SELECT id, person_id, attribution, asked_by, named_by, confidence, started_ms, "
            "ended_ms FROM face_tracks WHERE asset_id = ?",
            (asset_id,),
        )
        faces = await self.faces_of_many([str(row["id"]) for row in rows])
        out: list[Standing] = []
        for row in rows:
            found = faces.get(str(row["id"]))
            if not found:
                continue
            out.append(
                Standing(
                    track_id=str(row["id"]),
                    person_id=None if row["person_id"] is None else str(row["person_id"]),
                    attribution=(
                        None if row["attribution"] is None else Attribution(row["attribution"])
                    ),
                    asked_by=None if row["asked_by"] is None else AskedBy(row["asked_by"]),
                    vector=clearest(found).vector,
                    named_by=named_by_of(row["named_by"]),
                    confidence=None if row["confidence"] is None else float(row["confidence"]),
                    started_ms=int(row["started_ms"]),
                    ended_ms=int(row["ended_ms"]),
                )
            )
        return out

    async def write_successors(self, asset_id: str, pairs: Sequence[tuple[str, str]]) -> None:
        """Write down that each `(old, new)` appearance is one face, found again by a rescan.

        Every row that pointed at `old` is pointed at `new` in the same step, so the answer to "what
        is this face called now" is always one row away however many rescans there have been.
        """
        if not pairs:
            return
        stamp = now_ms()
        async with self._db.write() as connection:
            for old, new in pairs:
                await connection.execute(
                    "UPDATE face_successors SET successor_id = ? WHERE successor_id = ?", (new, old)
                )
                await connection.execute(
                    "INSERT INTO face_successors (track_id, successor_id, asset_id, created_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT(track_id) DO UPDATE SET "
                    "successor_id = excluded.successor_id",
                    (old, new, asset_id, stamp),
                )

    async def live_ids(self, track_ids: Sequence[str]) -> dict[str, str]:
        """Each appearance by the id it goes by now: its own, or the one a rescan found it as
        (`schema._CREATE_SUCCESSORS`), which every Undo reads its receipt's faces through."""
        wanted = list(dict.fromkeys(track_ids))
        out = {one: one for one in wanted}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            query, bound = in_clause(
                "SELECT track_id, successor_id FROM face_successors WHERE track_id IN (?*)",
                wanted[start : start + MAX_PAGE_SIZE],
            )
            for row in await self._db.fetch_all(query, bound):
                out[str(row["track_id"])] = str(row["successor_id"])
        return out

    async def picture_moments(self, track_ids: Sequence[str]) -> dict[str, int]:
        """When each appearance's picture was taken, in milliseconds into its file: the moment of
        its CLEAREST face, so a pressed picture plays from the frame it shows. Only the columns
        choosing needs, never the descriptions. One with no faces left is absent.
        """
        found: dict[str, list[_Moment]] = {}
        wanted = list(dict.fromkeys(track_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            query, bound = in_clause(
                "SELECT id, track_id, quality, timestamp_ms FROM face_detections "
                "WHERE track_id IN (?*)",
                wanted[start : start + MAX_PAGE_SIZE],
            )
            for row in await self._db.fetch_all(query, bound):
                found.setdefault(str(row["track_id"]), []).append(
                    _Moment(
                        id=str(row["id"]),
                        quality=float(row["quality"]),
                        timestamp_ms=int(row["timestamp_ms"]),
                    )
                )
        return {track: clearest(faces).timestamp_ms for track, faces in found.items()}

    async def turned_of(self, track_ids: Sequence[str], line: float) -> set[str]:
        """Which of these appearances are turned past `line`: their clearest face is, chosen as
        `picture_moments` chooses it, so the face judged is the face the screen shows. For the one
        screen that says so, a file's own faces; the whole-library question is `turned_away`."""
        found: dict[str, list[_Moment]] = {}
        wanted = list(dict.fromkeys(track_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            query, bound = in_clause(
                "SELECT id, track_id, quality, timestamp_ms, frontality FROM face_detections "
                "WHERE track_id IN (?*)",
                wanted[start : start + MAX_PAGE_SIZE],
            )
            for row in await self._db.fetch_all(query, bound):
                found.setdefault(str(row["track_id"]), []).append(
                    _Moment(
                        id=str(row["id"]),
                        quality=float(row["quality"]),
                        timestamp_ms=int(row["timestamp_ms"]),
                        frontality=None if row["frontality"] is None else float(row["frontality"]),
                    )
                )
        turned: set[str] = set()
        for track, faces in found.items():
            angle = clearest(faces).frontality
            if angle is not None and angle < line:
                turned.add(track)
        return turned

    async def faces_of_many(self, track_ids: Sequence[str]) -> dict[str, list[StoredFace]]:
        """The faces of several appearances, in one read. An appearance with none is absent.

        Grouped here rather than in SQL, since the caller picks the clearest face by a rule that
        lives in Python.
        """
        found: dict[str, list[StoredFace]] = {}
        wanted = list(dict.fromkeys(track_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            query, bound = in_clause(
                "SELECT * FROM face_detections WHERE track_id IN (?*) ORDER BY track_id, "
                "timestamp_ms",
                wanted[start : start + MAX_PAGE_SIZE],
            )
            for row in await self._db.fetch_all(query, bound):
                found.setdefault(str(row["track_id"]), []).append(_face(row))
        return found

    async def best_face_per_track(self) -> list[tuple[str, Vector]]:
        """One description per appearance, its best, for matching the whole library in one go,
        ordered so a re-match is reproducible."""
        rows = await self._db.fetch_all(
            "SELECT track_id, embedding FROM face_detections "
            "WHERE id IN (SELECT id FROM face_detections AS inner_faces "
            "WHERE inner_faces.track_id = face_detections.track_id "
            "ORDER BY quality DESC, id LIMIT 1) ORDER BY track_id",
            (),
        )
        return [(str(row["track_id"]), recognize.unpack(bytes(row["embedding"]))) for row in rows]

    async def attribute(
        self,
        track_id: str,
        person_id: str | None,
        *,
        confidence: float | None,
        attribution: Attribution | None,
        asked_by: AskedBy | None = None,
        named_by: NamedBy | None = None,
        named_at: int | Stamp | None = Stamp.NOW,
    ) -> None:
        """Attach a person to an appearance, or take one off, which clears the confidence too.

        `asked_by` is who asks: `MATCH` for the arithmetic, `GROUP` for a group being named. A
        writer that PUTS a question back (an Undo) passes nothing and the face keeps its word,
        which taking the person off does not clear (`schema._ADD_ASKED_BY`). `named_at` is an
        Undo's too: when the name it puts back was given. `named_by` is who gives it (`_giver`).
        """
        when = now_ms() if named_at is Stamp.NOW else named_at
        await self._db.execute(
            _ATTRIBUTE,
            _attributed(track_id, person_id, confidence, attribution, asked_by, named_by, when),
        )

    async def forget_attribution_without_a_person(self) -> int:
        """Clear the leftovers of an attribution whose person has been deleted. Returns how many.

        `face_tracks.person_id` is ON DELETE SET NULL, which leaves a confidence and a state
        describing a decision about nobody; nothing else clears them. The look is made before
        any write, so nothing else that saves waits for it.
        """
        cleared, more = 0, True
        while more:
            left = await self._db.fetch_all(_LEFT_BY_A_DELETED_PERSON, (MAX_PAGE_SIZE,))
            more = len(left) == MAX_PAGE_SIZE
            if left:
                query, bound = in_clause(_LET_GO_OF_NOBODY, [str(row["id"]) for row in left])
                async with self._db.write() as connection:
                    cleared += len(list(await connection.execute_fetchall(query, bound)))
        return cleared

    async def face_bands(
        self, user_id: str, *, revealed: bool, person_id: str | None = None
    ) -> dict[str, dict[str, int]]:
        """`face_bands_of`, over everybody or one person."""
        return await face_bands_of(self._db, user_id, revealed=revealed, person_id=person_id)

    async def attributed_heads(
        self, person_ids: Sequence[str], *, attribution: Attribution | None, each: int
    ) -> list[StoredTrack]:
        """The newest `each` faces of each of these people, narrowed to one kind when asked, in
        the order their own page reads (`attributed_to`): one statement for a page of cards."""
        if not person_ids or each <= 0:
            return []
        wanted = None if attribution is None else attribution.value
        rows = await self._db.fetch_all(
            _ATTRIBUTED_HEADS, (json.dumps(list(person_ids)), wanted, wanted, each)
        )
        return [_track(row) for row in rows]

    async def attributed_page(
        self,
        person_ids: Sequence[str],
        *,
        attribution: Attribution | None,
        limit: int,
        offset: int,
    ) -> list[StoredTrack]:
        """One page of these people's faces together, newest decision first.

        For a card whose first faces were not enough (every one of them on a file this viewer
        may not see) and for the nameless card, which is several people's faces as one.
        """
        if not person_ids:
            return []
        sql, params = in_clause(_ATTRIBUTED_PAGE, list(person_ids))
        wanted = None if attribution is None else attribution.value
        rows = await self._db.fetch_all(sql, [*params, wanted, wanted, limit, offset])
        return [_track(row) for row in rows]

    async def surest_matched(self, person_id: str, *, limit: int, offset: int) -> list[StoredTrack]:
        """One person's matched faces, the surest first. A page, for the card's best percentage:
        the first of these on a file the viewer may see is the answer."""
        rows = await self._db.fetch_all(_SUREST_MATCHED, (person_id, limit, offset))
        return [_track(row) for row in rows]

    async def surest_matched_heads(
        self, person_ids: Sequence[str], *, each: int
    ) -> dict[str, list[StoredTrack]]:
        """`surest_matched`'s first page for each of these people, by person: one statement for a
        page of cards. A person with no matched face is absent."""
        if not person_ids or each <= 0:
            return {}
        rows = await self._db.fetch_all(
            _SUREST_MATCHED_HEADS, (json.dumps(list(dict.fromkeys(person_ids))), each)
        )
        found: dict[str, list[StoredTrack]] = {}
        for row in rows:
            track = _track(row)
            found.setdefault(str(track.person_id), []).append(track)
        return found

    async def faces_of_person(self, person_id: str) -> list[PersonFace]:
        """EVERY face one person carries, most recent decision first, as the four facts a count
        and a page's choice need. Narrowed in SQL on the person (the partial index on
        `person_id`), so a busy library cannot crowd her out; a page reads the rest by id."""
        return [_person_face(row) for row in await self._db.fetch_all(PERSON_FACES, (person_id,))]

    async def shown_faces_of_person(
        self,
        person_id: str,
        user_id: str,
        *,
        revealed: bool,
        bands: Collection[str] | None,
        limit: int,
        offset: int,
    ) -> list[PersonFace]:
        """One page of `faces_of_person` on the files this user may be shown, narrowed to `bands`."""
        rows = await self._db.fetch_all(
            _PERSON_FACES_SHOWN,
            {
                "person": person_id,
                "bands": None if bands is None else json.dumps(sorted(bands)),
                "viewer": user_id,
                "reveal": 1 if revealed else 0,
                "limit": limit,
                "offset": offset,
            },
        )
        return [_person_face(row) for row in rows]

    async def take_back_a_cover(self, person_id: str, track_id: str, *, actor: Actor) -> bool:
        """Take off the cover this face gave the person, where it is still that face. True if so.

        The undo of a face that filled the gap, for a receipt that says one did, and **only while
        the cover is still exactly that face**: every other cover writer clears `cover_track_id`,
        so a chosen picture is a newer decision and stays. No clear mark is written, so the rule
        for an entity with no cover (`kernel/access/default_covers.py`) takes over. Written into
        the ledger in the same transaction (`sentences.COVER_WITHOUT_OBJECT`).
        """
        async with self._db.write() as connection:
            rows = list(
                await connection.execute_fetchall(
                    "UPDATE people SET cover_asset_id = NULL, cover_track_id = NULL, "
                    "cover_at_ms = NULL, cover_frame = NULL, cover_by_default = NULL "
                    "WHERE id = ? AND cover_track_id = ? AND cover_upload_id IS NULL "
                    "RETURNING id, name",
                    (person_id, track_id),
                )
            )
            if rows:
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="person", id=person_id, name=str(rows[0]["name"])),
                    payload=json.dumps({"cover": "none"}),
                )
                # The person's picture is drawn on every screen that lists them.
                shown = await who_may_see_this_thing(connection, "person", person_id)
                announce(shown, About.LIBRARY)
        return bool(rows)

    async def unattributed(self, recognizer: str) -> list[tuple[str, str, Vector]]:
        """Every appearance nobody has been attached to, with its file and best description: what
        clustering piles up and a new person is matched against.

        **Only the appearances described by `recognizer`**: two models' numbers are the same
        length and mean nothing to each other (see `measured_by_others`). The file comes back so a
        re-match knows which files to recount without asking per face.
        """
        rows = await self._db.sweep_all(UNATTRIBUTED, (recognizer,), what="facial fingerprints")
        return [
            (
                str(row["track_id"]),
                str(row["asset_id"]),
                recognize.unpack(bytes(row["embedding"])),
            )
            for row in rows
        ]

    async def unattributed_block(self, recognizer: str) -> Unnamed:
        """`unattributed` as one block of numbers, a row per appearance in the same order: what
        a grouping or a re-match hands to a step, never unpacked face by face here."""
        rows = await self._db.sweep_all(UNATTRIBUTED, (recognizer,), what="facial fingerprints")
        # A row per unnamed face, so in a thread: the event loop answers requests meanwhile.
        return await asyncio.to_thread(_unnamed_block, rows)

    async def names_sift_gave(self, recognizer: str, *, after: str, most: int) -> SiftNamed:
        """The next `most` faces Sift named past face `after`, in id order, each with its clearest
        description chosen as `unattributed` chooses it."""
        rows = await self._db.sweep_all(
            _NAMES_SIFT_GAVE,
            (recognizer, recognizer, Attribution.MATCHED.value, after, most),
            what="names Sift gave",
        )
        return await asyncio.to_thread(_sift_named, rows)

    async def asked(self, recognizer: str) -> list[Asked]:
        """Every question standing, with the person proposed, its confidence, who asked and the
        face's clearest description: what a re-match judges again beside `unattributed`, chosen
        exactly as that read chooses."""
        rows = await self._db.sweep_all(
            "SELECT t.id AS track_id, t.asset_id AS asset_id, t.person_id AS person_id, "
            "t.confidence AS confidence, d.embedding AS embedding, "
            # An older question put back is read by the rule `_REMEMBER_WHO_ASKED` stamped.
            "COALESCE(t.asked_by, CASE WHEN t.confidence IS NULL THEN 'group' ELSE 'match' END) "
            "AS asked_by "
            "FROM face_tracks AS t "
            "JOIN face_scans AS s ON s.asset_id = t.asset_id AND s.recognizer = ? "
            "JOIN face_detections AS d ON d.id = ("
            "  SELECT best.id FROM face_detections AS best "
            "   WHERE best.track_id = t.id "
            "   ORDER BY best.quality DESC, best.id LIMIT 1"
            ") "
            "WHERE t.person_id IS NOT NULL AND t.attribution = ? ORDER BY t.id",
            (recognizer, Attribution.SUGGESTED.value),
            what="face questions",
        )
        return await asyncio.to_thread(_questions, rows)

    async def restate(self, rulings: Sequence[Ruling]) -> set[str]:
        """Write a pass's rulings in ONE transaction, each only if its face is still where the pass
        read it. Returns the faces whose rows were written.

        A ruling that keeps the person and the state is a re-score and moves only the confidence,
        and who gave the name where it says; every other is `attribute`'s write. Both write who
        asked where the ruling says (`_asker`).
        """
        if not rulings:
            return set()
        async with self._db.write() as connection:
            return await self.restate_on(connection, rulings)

    async def restate_on(self, connection: Connection, rulings: Sequence[Ruling]) -> set[str]:
        """`restate` inside the caller's write."""
        landed: set[str] = set()
        stamp = now_ms()
        for ruling in rulings:
            was = ruling.was.value if ruling.was is not None else None
            guard = (ruling.track_id, ruling.was_person, was, was)
            if ruling.person_id == ruling.was_person and ruling.attribution == ruling.was:
                rows = await connection.execute_fetchall(
                    "UPDATE face_tracks SET confidence = ?, asked_by = COALESCE(?, asked_by), "
                    "named_by = COALESCE(?, named_by) "
                    "WHERE id = ? AND person_id IS ? AND (? IS NULL OR attribution = ?) "
                    "RETURNING id",
                    (
                        ruling.confidence,
                        _asker(ruling.asked_by, ruling.person_id, ruling.attribution),
                        ruling.named_by.value if ruling.named_by is not None else None,
                        *guard,
                    ),
                )
            else:
                held = ruling.person_id is not None
                rows = await connection.execute_fetchall(
                    "UPDATE face_tracks SET person_id = ?, confidence = ?, attribution = ?, "
                    "asked_by = COALESCE(?, asked_by), named_by = ?, "
                    "attributed_at = ? "
                    "WHERE id = ? AND person_id IS ? AND (? IS NULL OR attribution = ?) "
                    "RETURNING id",
                    (
                        ruling.person_id,
                        ruling.confidence if held else None,
                        ruling.attribution.value if held and ruling.attribution else None,
                        _asker(ruling.asked_by, ruling.person_id, ruling.attribution),
                        _giver(ruling.named_by, ruling.person_id, ruling.attribution),
                        stamp if held else None,
                        *guard,
                    ),
                )
            landed.update(str(row["id"]) for row in rows)
        return landed

    async def box_questions(
        self, recognizer: str, *, most: int, asset_ids: Sequence[str] | None = None
    ) -> list[tuple[str, str, str]]:
        """The faces a stash-box put somebody on the file of, not yet asked: `(face, file, who)`.

        Every such face in the library, or only in `asset_ids`. See `_BOX_QUESTIONS` for what
        makes one; bounded, like every list read here.
        """
        if asset_ids is None:
            rows = await self._db.fetch_all(_BOX_QUESTIONS_ALL, (recognizer, recognizer, most))
        else:
            wanted = list(dict.fromkeys(asset_ids))
            if not wanted:
                return []
            sql, params = in_clause(_BOX_QUESTIONS_IN, wanted)
            rows = await self._db.fetch_all(sql, (recognizer, recognizer, *params, most))
        return [(str(row["track_id"]), str(row["asset_id"]), str(row["person_id"])) for row in rows]
