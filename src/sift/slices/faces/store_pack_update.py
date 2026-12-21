# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a newer edition of a facial fingerprints file takes out of the one before it.

The file's row and its entries stay, so a person it still holds keeps whoever claimed her. What it
no longer holds goes as removing the file takes it (`store_pack_removal`): a person it dropped, and
a face it dropped from somebody it still holds, with each reference a claim of that face wrote for
a person here. A reference somebody confirmed on a face here (`track_id`), or that another file's
entry also gave that person, stays; so do the People themselves, their names, their other
references and the files filed under them. A face counts as held only under the model the newer
file was made with, so a file made again after a model change replaces every face it carried.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Set
from dataclasses import dataclass, field

from sift.kernel.db import Connection

_HELD = """
SELECT e.id AS entry_id, e.name AS name, e.claimed_person_id AS person_id,
       f.id AS face_id, f.crop_digest AS digest, f.crop_path AS crop_path,
       f.recognizer AS recognizer
  FROM pack_entries e LEFT JOIN pack_entry_faces f ON f.entry_id = e.id
 WHERE e.pack_id = ?
 ORDER BY e.id, f.id
"""

#: The references the dropped faces gave People, by the rule `store_pack_removal._BROUGHT` keeps.
#: `?1` is the file, `?2` the (person, picture) pairs dropped.
_GIVEN = """
SELECT DISTINCT r.id AS id, r.crop_path AS crop_path
  FROM json_each(?2) g
  JOIN face_references r ON r.person_id = json_extract(g.value, '$[0]')
                        AND r.crop_digest = json_extract(g.value, '$[1]')
 WHERE r.origin = 'pack' AND r.track_id IS NULL AND (r.pack_id IS NULL OR r.pack_id = ?1)
   AND NOT EXISTS (SELECT 1 FROM pack_entries e JOIN pack_entry_faces f ON f.entry_id = e.id
                    WHERE e.pack_id <> ?1 AND e.claimed_person_id = r.person_id
                      AND f.crop_digest = r.crop_digest)
 ORDER BY r.id
"""
_DROP_REFERENCES = "DELETE FROM face_references WHERE id IN (SELECT value FROM json_each(?))"
_DROP_FACES = "DELETE FROM pack_entry_faces WHERE id IN (SELECT value FROM json_each(?))"
_DROP_ENTRIES = "DELETE FROM pack_entries WHERE id IN (SELECT value FROM json_each(?))"
_NEW_EDITION = (
    "UPDATE face_packs SET version = ?, recognizer = ?, dimension = ?, digest = ?,"
    " installed_at = ? WHERE id = ?"
)


@dataclass(frozen=True, slots=True)
class Edition:
    """The newer file as its row records it."""

    version: str
    recognizer: str
    dimension: int
    digest: str
    installed_at: int


@dataclass
class Retracted:
    """What a newer edition took out: the people it no longer holds, by name, the references
    their dropped faces had given People, and the pictures to delete once the write has landed."""

    people: list[str] = field(default_factory=list)
    references: int = 0
    pictures: list[str] = field(default_factory=list)


async def retract_on(
    connection: Connection, pack_id: str, held: Mapping[str, Set[str]], edition: Edition
) -> Retracted:
    """Take out of `pack_id` every person and face the newer file no longer holds, inside the
    caller's write, and record the newer file on the row. `held` is each person's name, folded,
    to the pictures the newer file holds for them under `edition.recognizer`."""
    rows = list(await connection.execute_fetchall(_HELD, (pack_id,)))
    gone_entries: dict[str, str] = {}
    gone_faces: list[str] = []
    given: dict[tuple[str, str], None] = {}
    out = Retracted()
    for row in rows:
        name = str(row["name"])
        still = held.get(name.casefold())
        if still is None:
            gone_entries[str(row["entry_id"])] = name
        face_id = row["face_id"]
        if face_id is None:
            continue
        kept = (
            still is not None
            and str(row["digest"]) in still
            and str(row["recognizer"]) == edition.recognizer
        )
        if kept:
            continue
        gone_faces.append(str(face_id))
        if row["crop_path"]:
            out.pictures.append(str(row["crop_path"]))
        if row["person_id"] is not None:
            given[(str(row["person_id"]), str(row["digest"]))] = None
    pairs = json.dumps([list(pair) for pair in given])
    references = list(await connection.execute_fetchall(_GIVEN, (pack_id, pairs)))
    await connection.execute(
        _DROP_REFERENCES, (json.dumps([str(one["id"]) for one in references]),)
    )
    await connection.execute(_DROP_FACES, (json.dumps(gone_faces),))
    await connection.execute(_DROP_ENTRIES, (json.dumps(list(gone_entries)),))
    await connection.execute(
        _NEW_EDITION,
        (
            edition.version,
            edition.recognizer,
            edition.dimension,
            edition.digest,
            edition.installed_at,
            pack_id,
        ),
    )
    out.people = list(gone_entries.values())
    out.references = len(references)
    out.pictures.extend(str(one["crop_path"]) for one in references if one["crop_path"])
    return out
