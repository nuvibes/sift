# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading what the review list keeps (`schema_kept`), and a group's first faces."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Row
from sift.slices.faces.models import AskedBy
from sift.slices.faces.receipts import IDENTIFIED_QUEUE, NAMED_FROM_GROUPS, NAMED_GROUPS
from sift.slices.faces.store_records import StoredTrack, _track
from sift.slices.faces.store_tracks import TracksStore


@dataclass(frozen=True, slots=True)
class Disagreeing:
    """One kept disagreement as a viewer may be told it, before its face is read."""

    track_id: str
    person_id: str
    asset_id: str
    source: str
    #: Whether the viewer's vault conceals the file (`viewer_assets.concealed`).
    concealed: bool


@dataclass(frozen=True, slots=True)
class Refusals:
    """How many of a group's unnamed faces were refused as one person."""

    all: int = 0
    #: Those on files the asking viewer may be shown: the only count a screen may draw from.
    seen: int = 0


@dataclass(frozen=True, slots=True)
class Near:
    """One kept likeness of a group to a person (`schema_kept._CREATE_NEAR`)."""

    pile_id: str
    person_id: str
    likeness: float
    #: Over the ask line, so the group may be offered for its likeness alone.
    near: bool
    #: The person is known by a stash-box's starter pictures alone.
    starters: bool


@dataclass(frozen=True, slots=True)
class NearState:
    """Whether the kept likenesses are current: `kept` equals `moved` for the `recognizer`."""

    moved: int
    kept: int | None
    recognizer: str | None


#: The kept disagreements on files this viewer may be shown, in the tab's order. `:reveal` is
#: whether a concealed file comes back at all, as `standing_of` reads it. CROSS JOIN: the kept
#: rows drive, never the viewer's row for every file in the library.
_DISAGREEING_SHOWN = """
SELECT d.track_id, d.person_id, d.asset_id, d.source, va.concealed
  FROM face_disagreements AS d
  CROSS JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = d.asset_id
 WHERE d.recognizer = :recognizer AND (:reveal = 1 OR va.concealed = 0)
 ORDER BY d.track_id, d.person_id
"""

#: How many of those each person has.
_DISAGREEING_COUNTS = """
SELECT d.person_id AS person_id, COUNT(*) AS rows_of
  FROM face_disagreements AS d
  CROSS JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = d.asset_id
 WHERE d.recognizer = :recognizer AND (:reveal = 1 OR va.concealed = 0)
 GROUP BY d.person_id
"""

#: One page of those about the people `:people` names, in the tab's order. The rows are walked in
#: that order and the walk stops at the page's end; `+d.person_id` keeps the per-person index
#: (`ix_face_disagreements_person`) from reading every row of those people and sorting them.
_DISAGREEING_PAGE = """
SELECT d.track_id, d.person_id, d.asset_id, d.source, va.concealed
  FROM face_disagreements AS d
  CROSS JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = d.asset_id
 WHERE d.recognizer = :recognizer AND (:reveal = 1 OR va.concealed = 0)
   AND +d.person_id IN (SELECT value FROM json_each(:people))
 ORDER BY d.track_id, d.person_id
 LIMIT :limit OFFSET :offset
"""

#: How many of each person's questions each asker put, on files this viewer may be shown
#: (`:reveal` as above). The index is named, or every face of a person is read. A question from
#: before the asker was written down is told by its number, as `Store.asked` tells it.
_ASKED_BY = """
SELECT t.person_id AS person_id,
       COALESCE(t.asked_by, CASE WHEN t.confidence IS NULL THEN 'group' ELSE 'match' END) AS asker,
       COUNT(*) AS faces
  FROM json_each(:people) AS p
  CROSS JOIN face_tracks AS t INDEXED BY ix_face_tracks_person_suggested
         ON t.person_id = p.value AND t.attribution = 'suggested'
  CROSS JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = t.asset_id
 WHERE :reveal = 1 OR va.concealed = 0
 GROUP BY t.person_id, asker
"""

#: The first `?` unnamed faces of each group, in the group's own order: one short range of
#: `ix_face_tracks_pile_heads` per group.
_PILE_HEADS = """
SELECT t.* FROM json_each(?) AS p
  JOIN face_tracks AS t ON t.id IN (
       SELECT x.id FROM face_tracks AS x
        WHERE x.pile_id = p.value AND x.person_id IS NULL
        ORDER BY x.quality DESC, x.id LIMIT ?)
"""

#: `_PILE_HEADS` for groups asked about as somebody, each `:pairs` item a `[group, person]`: the
#: faces refused as that person are passed over. A negative `:each` is every face.
_PILE_ASKED = """
SELECT t.*, p.key AS pair FROM json_each(:pairs) AS p
  JOIN face_tracks AS t ON t.id IN (
       SELECT x.id FROM face_tracks AS x
        WHERE x.pile_id = json_extract(p.value, '$[0]') AND x.person_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM face_rejections AS r
               WHERE r.track_id = x.id AND r.person_id = json_extract(p.value, '$[1]'))
        ORDER BY x.quality DESC, x.id LIMIT :each)
"""

#: How many of some groups' unnamed faces were refused as each person, and how many of those are
#: on files this viewer may be shown (`:reveal` as above), from the refusals' side: there are far
#: fewer refusals than faces in groups. CROSS JOIN keeps the refusals driving, however many the
#: planner's statistics guess there are; only the asked groups' rows come back.
_REFUSALS_BY_PILE = """
SELECT t.pile_id AS pile_id, r.person_id AS person_id, COUNT(*) AS refused,
       COUNT(CASE WHEN :reveal = 1 OR va.concealed = 0 THEN va.asset_id END) AS seen
  FROM face_rejections AS r
  CROSS JOIN face_tracks AS t ON t.id = r.track_id
  LEFT JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = t.asset_id
 WHERE t.pile_id IN (SELECT value FROM json_each(:piles)) AND t.person_id IS NULL
 GROUP BY t.pile_id, r.person_id
"""

_NEAR_STATE = "SELECT moved, kept, recognizer FROM face_near_state WHERE id = 1"
_NEAR_ROWS = "SELECT pile_id, person_id, likeness, near, starters FROM face_pile_near"

#: Some people's proposals, each person's surest first from the `:skip`th, at most `:each` a
#: person, read by `ix_face_tracks_person_suggested`: what a page of the proposals tier draws.
_PROPOSED_OF = """
SELECT t.* FROM json_each(:people) AS p
  JOIN face_tracks AS t ON t.id IN (
       SELECT x.id FROM face_tracks AS x
        WHERE x.person_id = p.value AND x.attribution = 'suggested'
        ORDER BY x.confidence IS NULL, x.confidence DESC, x.id DESC
        LIMIT :each OFFSET :skip)
"""

#: The files each of some groups' unnamed faces are in, once each.
_UNNAMED_FILES = (
    "SELECT DISTINCT t.pile_id AS pile_id, t.asset_id AS asset_id FROM json_each(?) AS p"
    " JOIN face_tracks AS t ON t.pile_id = p.value AND t.person_id IS NULL"
)

#: How many unnamed faces each of some groups holds, as their writers keep it.
_UNNAMED_OF = (
    "SELECT k.pile_id AS pile_id, k.unnamed AS unnamed FROM json_each(?) AS p"
    " JOIN face_pile_unnamed AS k ON k.pile_id = p.value"
)


def proposed_order(track: StoredTrack) -> tuple[bool, float, tuple[int, ...]]:
    """`proposed`'s order as a key: surest first, no confidence last, the larger id first."""
    sure = track.confidence
    # The id descending, as a key that sorts ascending: each character's code turned round.
    return (sure is None, -(sure or 0.0), tuple(-ord(one) for one in track.id))


def _disagreeing(row: Row) -> Disagreeing:
    return Disagreeing(
        track_id=str(row["track_id"]),
        person_id=str(row["person_id"]),
        asset_id=str(row["asset_id"]),
        source=str(row["source"]),
        concealed=bool(row["concealed"]),
    )


def _by_pair(rows: Sequence[Row]) -> list[tuple[int, StoredTrack]]:
    """Each face with its pair's place in the asked list, clearest first."""
    tracks = [(int(row["pair"]), _track(row)) for row in rows]
    return sorted(tracks, key=lambda one: (-one[1].quality, one[1].id))


#: Every face an Undo took one person's name off, where the name came with its group.
_TAKEN_BACK = """
SELECT DISTINCT f.value AS track_id
  FROM workbench_decision_subjects AS s
  CROSS JOIN workbench_decisions AS d ON d.id = s.decision_id
  JOIN json_each(d.payload) AS kept ON kept.key IN ('track_ids', 'matched', 'offered')
  JOIN json_each(kept.value) AS f
 WHERE s.kind = 'person' AND s.subject_id = ? AND d.queue = ? AND d.reversed_at IS NOT NULL
   AND json_extract(d.payload, '$.act') IN (?, ?)
"""


class KeptStore(TracksStore):
    """The kept disagreements and likenesses, and a few faces of each group."""

    async def disagreements_shown(
        self, recognizer: str, viewer_id: str, *, reveal: bool
    ) -> list[Disagreeing]:
        """Every kept disagreement for `recognizer` on a file this viewer may be shown."""
        rows = await self._db.fetch_all(
            _DISAGREEING_SHOWN,
            {"viewer": viewer_id, "recognizer": recognizer, "reveal": 1 if reveal else 0},
        )
        return [_disagreeing(row) for row in rows]

    async def disagreement_counts(
        self, recognizer: str, viewer_id: str, *, reveal: bool
    ) -> dict[str, int]:
        """`disagreements_shown`, counted per person."""
        rows = await self._db.fetch_all(
            _DISAGREEING_COUNTS,
            {"viewer": viewer_id, "recognizer": recognizer, "reveal": 1 if reveal else 0},
        )
        return {str(row["person_id"]): int(row["rows_of"]) for row in rows}

    async def disagreements_page(
        self,
        recognizer: str,
        viewer_id: str,
        *,
        reveal: bool,
        people: Sequence[str],
        limit: int,
        offset: int,
    ) -> list[Disagreeing]:
        """One page of `disagreements_shown` about these people."""
        rows = await self._db.fetch_all(
            _DISAGREEING_PAGE,
            {
                "viewer": viewer_id,
                "recognizer": recognizer,
                "reveal": 1 if reveal else 0,
                "people": json.dumps(sorted(people)),
                "limit": max(0, limit),
                "offset": max(0, offset),
            },
        )
        return [_disagreeing(row) for row in rows]

    async def pile_heads(
        self, pile_ids: Sequence[str], *, each: int
    ) -> dict[str, list[StoredTrack]]:
        """The first `each` unnamed faces of each group, in `tracks_in_piles`' order. Every
        asked-for group is present, empty when it has none."""
        found: dict[str, list[StoredTrack]] = {one: [] for one in dict.fromkeys(pile_ids)}
        if not found or each <= 0:
            return found
        rows = await self._db.fetch_all(_PILE_HEADS, (json.dumps(list(found)), each))
        for row in rows:
            found[str(row["pile_id"])].append(_track(row))
        for faces in found.values():
            faces.sort(key=lambda track: (-track.quality, track.id))
        return found

    async def faces_asked(
        self, pairs: Sequence[tuple[str, str]], *, each: int | None = None
    ) -> dict[tuple[str, str], list[StoredTrack]]:
        """The first `each` faces, or every one, of each `(group, person)` that a question about
        that person still asks: unnamed, and not refused as them. In `pile_heads`' order, every
        asked-for pair present."""
        found: dict[tuple[str, str], list[StoredTrack]] = {one: [] for one in pairs}
        if not found:
            return found
        asked = list(found)
        rows = await self._db.fetch_all(
            _PILE_ASKED, {"pairs": json.dumps(asked), "each": -1 if each is None else each}
        )
        # On a worker thread, as `tracks_in_piles`: a group can hold thousands of faces.
        for pair, track in await asyncio.to_thread(_by_pair, rows):
            found[asked[pair]].append(track)
        return found

    async def refusals_by_pile(
        self, pile_ids: Sequence[str], viewer_id: str, *, reveal: bool
    ) -> dict[tuple[str, str], Refusals]:
        """How many of each group's unnamed faces have been refused as each person, keyed
        `(pile, person)`; a pair with none is absent. A refusal is kept per face, so it still
        says so after the group is rebuilt under a new id."""
        wanted = list(dict.fromkeys(pile_ids))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(
            _REFUSALS_BY_PILE,
            {"viewer": viewer_id, "reveal": 1 if reveal else 0, "piles": json.dumps(wanted)},
        )
        return {
            (str(row["pile_id"]), str(row["person_id"])): Refusals(
                all=int(row["refused"]), seen=int(row["seen"])
            )
            for row in rows
        }

    async def unnamed_files_of_piles(self, pile_ids: Sequence[str]) -> dict[str, list[str]]:
        """The files each group's unnamed faces are in, in one read; a group with none is absent."""
        wanted = list(dict.fromkeys(pile_ids))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(_UNNAMED_FILES, (json.dumps(wanted),))
        found: dict[str, list[str]] = {}
        for row in rows:
            found.setdefault(str(row["pile_id"]), []).append(str(row["asset_id"]))
        return found

    async def group_names_taken_back(self, person_id: str) -> set[str]:
        """The faces an Undo took this person's name off, where the name came with its group."""
        present = await self._db.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
            "('workbench_decisions', 'workbench_decision_subjects')",
            (),
        )
        if len(present) < 2:
            return set()
        rows = await self._db.fetch_all(
            _TAKEN_BACK, (person_id, IDENTIFIED_QUEUE, NAMED_GROUPS, NAMED_FROM_GROUPS)
        )
        faces = [str(row["track_id"]) for row in rows]
        return set((await self.live_ids(faces)).values())

    async def near_state(self) -> NearState:
        """Where the kept likenesses stand against their writers."""
        row = await self._db.fetch_one(_NEAR_STATE, ())
        if row is None:  # pragma: no cover (the schema step writes the row)
            return NearState(moved=1, kept=None, recognizer=None)
        return NearState(
            moved=int(row["moved"]),
            kept=None if row["kept"] is None else int(row["kept"]),
            recognizer=None if row["recognizer"] is None else str(row["recognizer"]),
        )

    async def near_rows(self) -> list[Near]:
        """Every kept likeness."""
        rows = await self._db.fetch_all(_NEAR_ROWS, ())
        return [
            Near(
                pile_id=str(row["pile_id"]),
                person_id=str(row["person_id"]),
                likeness=float(row["likeness"]),
                near=bool(row["near"]),
                starters=bool(row["starters"]),
            )
            for row in rows
        ]

    async def keep_near(
        self, rows: Sequence[Near], *, at: int, recognizer: str, tell: bool = False
    ) -> None:
        """Replace the kept likenesses with `rows`, worked out when `moved` was `at`; `tell`
        rings the bell on the commit."""
        async with self._db.write() as connection:
            if tell:
                announce(EVERY_ADMIN, About.LIBRARY)
            await connection.execute("DELETE FROM face_pile_near", ())
            await connection.executemany(
                "INSERT INTO face_pile_near (pile_id, person_id, likeness, near, starters)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (one.pile_id, one.person_id, one.likeness, int(one.near), int(one.starters))
                    for one in rows
                ],
            )
            await connection.execute(
                "UPDATE face_near_state SET kept = ?, recognizer = ? WHERE id = 1",
                (at, recognizer),
            )

    async def proposed_of(
        self, person_ids: Sequence[str], *, each: int, skip: int = 0
    ) -> dict[str, list[StoredTrack]]:
        """Each of these people's proposals in `proposed`'s order, from the `skip`th, at most
        `each` a person; a person with none past `skip` is absent."""
        wanted = list(dict.fromkeys(person_ids))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(
            _PROPOSED_OF, {"people": json.dumps(wanted), "each": each, "skip": skip}
        )
        found: dict[str, list[StoredTrack]] = {}
        for track in sorted((_track(row) for row in rows), key=proposed_order):
            found.setdefault(str(track.person_id), []).append(track)
        return found

    async def askers_of(
        self, person_ids: Sequence[str], viewer_id: str, *, reveal: bool
    ) -> dict[str, dict[AskedBy, int]]:
        """Who put each of these people's questions, counted; a person with none is absent."""
        wanted = list(dict.fromkeys(person_ids))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(
            _ASKED_BY,
            {"people": json.dumps(wanted), "viewer": viewer_id, "reveal": 1 if reveal else 0},
        )
        found: dict[str, dict[AskedBy, int]] = {}
        for row in rows:
            found.setdefault(str(row["person_id"]), {})[AskedBy(row["asker"])] = int(row["faces"])
        return found

    async def unnamed_of(self, pile_ids: Sequence[str]) -> dict[str, int]:
        """How many unnamed faces each of these groups holds; a group with none is absent."""
        wanted = list(dict.fromkeys(pile_ids))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(_UNNAMED_OF, (json.dumps(wanted),))
        return {str(row["pile_id"]): int(row["unnamed"]) for row in rows}
