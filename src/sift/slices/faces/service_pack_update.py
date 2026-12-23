# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking in a facial fingerprints file fetched from an address somebody subscribed to.

The first file is taken in as a chosen file is (`PacksMixin.import_pack`). Each newer one replaces
the one before it in place (`store_pack_update`): the people it still holds stay with whoever
claimed them and gain its new faces, and what it no longer holds goes as removing the file takes
it. Nothing here starts a pass over the library: the caller asks for the pass over held facial
fingerprints, as a chosen file's import does, and that compares numbers already stored.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_FACIAL_FINGERPRINTS
from sift.kernel.workbench import DOER, Preview, Recorded, Worded
from sift.slices.faces import packs, recognize, weights
from sift.slices.faces.models import Origin
from sift.slices.faces.service_packs import PacksMixin
from sift.slices.faces.service_references import ReferencesMixin
from sift.slices.faces.store_pack_update import Edition, retract_on
from sift.slices.faces.store_records import now_ms

log = get_logger(__name__)

#: Faces one write gives a person from a file, as a person holds at most this many references.
GIVEN_PER_WRITE = 64

#: Written and read back here alone.
PACK_UPDATED_QUEUE = "pack-updated"


@dataclass(frozen=True, slots=True)
class Updated:
    """What one file from an address did: the file's id, how many people it holds and how many of
    them are new, the faces it held that were not held before, and the people it no longer holds.
    `unchanged` is a file identical to the one already taken in, which wrote nothing."""

    pack_id: str
    people: int
    fresh: int
    added: int
    dropped: int
    unchanged: bool = False


class PackUpdateMixin(ReferencesMixin, PacksMixin):
    """A subscribed file, taken in or replacing the one before it."""

    async def take_in_from_address(
        self, raw: bytes, *, pack_id: str | None, source: str
    ) -> Updated:
        """Read `raw` with the reader a chosen file goes through, before anything is written, and
        take it in: as a new file where `pack_id` is None or gone, else in place of that one.
        `source` is the subscription's name, which its waiting people say they came from. Raises
        `PackError` with the sentence to show, having changed nothing."""
        await self._require_enabled()
        configured = await self.configuration()
        _, expected = weights.pairing(configured.family)
        pack = packs.read(raw, expect_recognizer=expected.revision)
        row = None if pack_id is None else await self._store.pack_row(pack_id)
        if pack_id is None or row is None:
            before: set[str] = set()
            pack_id = await self._store.record_pack(
                name=pack.name,
                version=pack.version,
                recognizer=pack.recognizer,
                dimension=pack.dimension,
                digest=pack.digest,
                library=pack.library,
            )
            dropped: list[str] = []
        elif str(row["digest"]) == pack.digest:
            return Updated(
                pack_id=pack_id or "", people=0, fresh=0, added=0, dropped=0, unchanged=True
            )
        else:
            before = await self._store.pack_entry_names(pack_id)
            dropped = await self._replace_edition(pack_id, pack)
        earlier = await self._store.pack_face_ids(pack_id)
        added = 0
        for person in pack.people:
            added += await self._keep_unplaced(pack_id, person, source=source)
        await self._give_to_claimed(pack_id, earlier)
        fresh = sum(1 for person in pack.people if person.name.casefold() not in before)
        await self._record_update(
            source, people=len(pack.people), fresh=fresh, dropped=len(dropped)
        )
        log.info(
            "faces.pack.updated",
            people=len(pack.people),
            fresh=fresh,
            added=added,
            dropped=len(dropped),
        )
        return Updated(
            pack_id=pack_id, people=len(pack.people), fresh=fresh, added=added, dropped=len(dropped)
        )

    async def _replace_edition(self, pack_id: str, pack: packs.Pack) -> list[str]:
        """Take out what the newer file no longer holds and record it on the row, in one write."""
        held: dict[str, set[str]] = {}
        for person in pack.people:
            held.setdefault(person.name.casefold(), set()).update(
                face.digest for face in person.faces
            )
        edition = Edition(
            version=pack.version,
            recognizer=pack.recognizer,
            dimension=pack.dimension,
            digest=pack.digest,
            installed_at=now_ms(),
        )
        async with self._store.database.write() as connection:
            retracted = await retract_on(connection, pack_id, held, edition)
            announce(EVERY_ADMIN, About.LIBRARY)
        await self._store.remove_entry_pictures(retracted.pictures)
        return retracted.people

    async def _give_to_claimed(self, pack_id: str, earlier: set[str]) -> int:
        """Give each person who claimed one of this file's people the faces it holds for them that
        were not among `earlier`, as the claim gave the ones before; a face somebody took off her
        since is never given back. Returns how many references were written."""
        written = 0
        for entry in await self._store.claimed_entries(pack_id):
            person_id = str(entry["claimed_person_id"])
            held = await self._entry_held(entry)
            newer = [(face, crop) for face, crop in held.faces if str(face["id"]) not in earlier]
            # A stranger's file may hold any number of faces for one person: a page a write.
            for start in range(0, len(newer), GIVEN_PER_WRITE):
                pictures: list[tuple[Path, bytes]] = []
                async with self._store.database.write() as connection:
                    for face, crop in newer[start : start + GIVEN_PER_WRITE]:
                        reference_id = await self._store.add_reference_on(
                            connection,
                            person_id,
                            pictures=pictures,
                            vector=recognize.unpack(bytes(face["embedding"])),
                            quality=float(face["quality"]),
                            crop=crop,
                            digest=str(face["crop_digest"]),
                            origin=Origin.PACK,
                            recognizer=str(face["recognizer"]),
                        )
                        written += reference_id is not None
                    # Her page counts her reference pictures.
                    announce(EVERY_ADMIN, About.LIBRARY)
                await self._store.write_pictures(pictures)
                await asyncio.sleep(0)
        return written

    async def _record_update(self, source: str, *, people: int, fresh: int, dropped: int) -> None:
        """One History line for the file taken in. Final: the next file, or a Remove, is the undo."""
        if self._recorder is None:
            return
        async with self._store.database.write() as connection:
            # App History draws the line.
            announce(EVERY_ADMIN, About.LIBRARY)
            await self._recorder.record_on(
                connection,
                queue=PACK_UPDATED_QUEUE,
                user_id=None,
                via=VIA_FACIAL_FINGERPRINTS,
                title=f"Imported the facial fingerprints file from {source}",
                detail="",
                payload=json.dumps(
                    {"from": source, "people": people, "fresh": fresh, "dropped": dropped}
                ),
            )


def _people(count: int) -> str:
    return f"{count:,} {'person' if count == 1 else 'people'}"


class UpdatedPackRecords:
    """A subscribed file taken in, in History: what it brought, and no Undo of its own."""

    name = PACK_UPDATED_QUEUE
    reversible = False

    async def pictures_of(self, viewer: object, payload: str) -> tuple[Preview, ...]:
        """Nothing: a fingerprint is no file."""
        return ()

    async def reverse(self, viewer: object, receipt_id: str, payload: str) -> bool:
        """Nothing to put back. See the class."""
        return False

    def worded(self, recorded: Recorded) -> Worded | None:
        """ "Sift imported the facial fingerprints file from Night Shift", and under it what came."""
        held = recorded.held()
        source, people, fresh = held.get("from"), held.get("people"), held.get("fresh")
        dropped = held.get("dropped")
        if not isinstance(source, str) or not isinstance(people, int) or not isinstance(fresh, int):
            return None
        said = (DOER, f" imported the facial fingerprints file from {source}")
        more = [
            f"The file has {_people(people)}, and {fresh:,} {'is' if fresh == 1 else 'are'} new."
        ]
        if isinstance(dropped, int) and dropped:
            more.append(
                f"The file no longer has {_people(dropped)}, so Sift removed the faces that came "
                "with the file."
            )
        return Worded(said=said, more=tuple(more))
