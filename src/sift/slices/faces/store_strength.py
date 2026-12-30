# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a person's strength is read from, and the cap on the faces Sift files of her itself."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.access import Viewer
from sift.kernel.access.ranked import VIEWER_FILES, ranked_among
from sift.kernel.db import Connection, Row
from sift.kernel.sql_splice import splice
from sift.slices.faces.models import GIVEN_BY_A_PERSON, Attribution, Origin
from sift.slices.faces.store_models import ModelsStore
from sift.slices.faces.store_tracks import face_bands_of


@dataclass(frozen=True, slots=True)
class Counted:
    """One person's numbers behind her strength: her pictures by where they came from, and her
    faces in the library by what Sift did with them."""

    imported: int = 0
    confirmed: int = 0
    learned: int = 0
    turned: int = 0
    matched: int = 0
    asked: int = 0
    yes: int = 0
    no: int = 0


#: Her own pictures by origin, and the turned faces held for her and never compared.
_PICTURES = (
    "SELECT person_id, origin, COUNT(*) AS n FROM face_references "
    "WHERE origin != 'seed' {{WHO}}GROUP BY person_id, origin "
    "UNION ALL SELECT e.claimed_person_id, 'turned', COUNT(*) FROM pack_entry_faces AS f "
    "JOIN pack_entries AS e ON e.id = f.entry_id "
    "WHERE f.turned = 1 AND e.claimed_person_id IS NOT NULL {{WHO_HELD}}"
    "GROUP BY e.claimed_person_id"
)

#: Everybody's faces by attribution, whatever file they are in, for a caller with no viewer.
_FACES = (
    "SELECT person_id, attribution, COUNT(*) AS n FROM face_tracks "
    "WHERE person_id IS NOT NULL AND attribution IS NOT NULL {{WHO}}GROUP BY person_id, attribution"
)
#: The same in the files with no place left, which no viewer's stored counts hold.
_PLACELESS_FACES = (
    "SELECT f.person_id, f.attribution, COUNT(*) AS n FROM placeless_assets AS p "
    "CROSS JOIN face_tracks AS f ON f.asset_id = p.asset_id "
    "WHERE f.person_id IS NOT NULL AND f.attribution IS NOT NULL {{WHO}}"
    "GROUP BY f.person_id, f.attribution"
)
#: The faces refused as her, in any file or in the viewer's own, each file looked up.
_REFUSED = (
    "SELECT j.person_id, COUNT(*) AS n FROM face_rejections AS j {{WHERE}}GROUP BY j.person_id"
)
_SEEN = splice(
    "JOIN face_tracks AS t ON t.id = j.track_id "
    "WHERE EXISTS ({{VIEWER_FILES}} AND va.asset_id = t.asset_id) ",
    VIEWER_FILES=VIEWER_FILES,
)

_ONE = "AND person_id = :person "
_PICTURES_ALL = splice(_PICTURES, WHO="", WHO_HELD="")
_PICTURES_ONE = splice(_PICTURES, WHO=_ONE, WHO_HELD="AND e.claimed_person_id = :person ")
_FACES_SHAPES = {True: splice(_FACES, WHO=_ONE), False: splice(_FACES, WHO="")}
_PLACELESS_SHAPES = {
    True: splice(_PLACELESS_FACES, WHO="AND f.person_id = :person "),
    False: splice(_PLACELESS_FACES, WHO=""),
}
#: By whether it is one person, and whether it is the viewer's files alone.
_REFUSED_SHAPES = {
    (False, False): splice(_REFUSED, WHERE=""),
    (True, False): splice(_REFUSED, WHERE="WHERE j.person_id = :person "),
    (False, True): splice(_REFUSED, WHERE=_SEEN),
    (True, True): splice(_REFUSED, WHERE=_SEEN + "AND j.person_id = :person "),
}

_BY_ORIGIN = {
    Origin.ADDED.value: "imported",
    Origin.PACK.value: "imported",
    Origin.CONFIRMED.value: "confirmed",
    Origin.RECOGNIZED.value: "learned",
    "turned": "turned",
}
_BY_ATTRIBUTION = {
    Attribution.MATCHED.value: "matched",
    Attribution.SUGGESTED.value: "asked",
    Attribution.CONFIRMED.value: "yes",
}

#: How many more faces Sift may file of her itself: never more than people gave of her.
_ROOM = (
    "SELECT COALESCE(SUM(origin IN (?, ?, ?)), 0) - COALESCE(SUM(origin = ?), 0) AS room "
    "FROM face_references WHERE person_id = ?"
)


class StrengthStore(ModelsStore):
    """The counts a person's strength rests on, and the cap on Sift's own picks of her."""

    async def strength_counts(
        self, person_id: str | None = None, *, viewer: Viewer | None = None
    ) -> dict[str, Counted]:
        """Everybody's numbers (or one person's), her faces counted in the files `viewer` may see:
        off the counts kept for that viewer, never by reading the faces."""
        person = {} if person_id is None else {"person": person_id}
        one = person_id is not None
        found: dict[str, dict[str, int]] = {}
        for row in await self._db.fetch_all(_PICTURES_ONE if one else _PICTURES_ALL, person):
            _add(found, row["person_id"], _BY_ORIGIN.get(str(row["origin"])), int(row["n"]))
        among = None if viewer is None else await ranked_among(self._db, viewer)
        faces: list[Row] = []
        if viewer is None:
            faces = await self._db.fetch_all(_FACES_SHAPES[one], person)
        else:
            bands = await face_bands_of(
                self._db, viewer.id, revealed=viewer.show_hidden, person_id=person_id
            )
            for who, counts in bands.items():
                for band, n in counts.items():
                    _add(found, who, _BY_ATTRIBUTION.get(band), n)
            if among is None:
                faces = await self._db.fetch_all(_PLACELESS_SHAPES[one], person)
        for row in faces:
            _add(found, row["person_id"], _BY_ATTRIBUTION.get(str(row["attribution"])), row["n"])
        refused = _REFUSED_SHAPES[(one, among is not None)]
        for row in await self._db.fetch_all(refused, {**person, **(among or {})}):
            _add(found, row["person_id"], "no", row["n"])
        return {who: Counted(**numbers) for who, numbers in found.items()}

    async def room_for_picks_on(self, connection: Connection, person_id: str) -> int:
        """How many faces Sift may still file as her references itself, inside the caller's write:
        the pictures people gave less the ones it filed already, never below none."""
        rows = list(
            await connection.execute_fetchall(
                _ROOM, (*GIVEN_BY_A_PERSON, Origin.RECOGNIZED.value, person_id)
            )
        )
        return max(0, int(rows[0]["room"])) if rows else 0

    async def picks_over_cap(self) -> list[tuple[str, int]]:
        """The people with more of Sift's own picks than pictures people gave, and by how many."""
        rows = await self._db.fetch_all(
            "SELECT person_id, SUM(origin = ?) - SUM(origin IN (?, ?, ?)) AS over "
            "FROM face_references GROUP BY person_id HAVING over > 0 ORDER BY person_id",
            (Origin.RECOGNIZED.value, *GIVEN_BY_A_PERSON),
        )
        return [(str(row["person_id"]), int(row["over"])) for row in rows]

    async def retire_picks_on(
        self, connection: Connection, person_id: str, over: int
    ) -> Sequence[str]:
        """Take her `over` oldest picks out of her references, inside the caller's write. The
        faces keep their name; the pictures are the tidy-up's, as every removed reference's."""
        rows = await connection.execute_fetchall(
            "DELETE FROM face_references WHERE id IN (SELECT id FROM face_references "
            "WHERE person_id = ? AND origin = ? ORDER BY id LIMIT ?) RETURNING id",
            (person_id, Origin.RECOGNIZED.value, over),
        )
        return [str(row["id"]) for row in rows]


def _add(found: dict[str, dict[str, int]], who: object, field: str | None, n: object) -> None:
    if who is None or field is None:
        return
    numbers = found.setdefault(str(who), {})
    numbers[field] = numbers.get(field, 0) + int(str(n))
