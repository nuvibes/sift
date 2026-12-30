# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups clearly somebody's, named by a pass without a question."""

from __future__ import annotations

import json
from asyncio import sleep
from collections.abc import Sequence

from sift.kernel.access.sentences import FACES_MATCHED, counted_faces, faces_of_person
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db_writer import PagePacer, timed_writes
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_FACES, Subject
from sift.slices.faces import tuning
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.receipts import IDENTIFIED_QUEUE, NAMED_FROM_GROUPS
from sift.slices.faces.service_may_be import MayBeMixin
from sift.slices.faces.store import Ruling, StoredTrack
from sift.slices.faces.store_kept import Near, Refusals

log = get_logger(__name__)

#: The first and the most faces named per turn at the writer.
_NAMED_FIRST_PAGE = 50
_NAMED_PER_WRITE = 500


class ClearGroupsMixin(MayBeMixin):
    """Naming a group with nobody asked, where its likeness leaves no question."""

    async def name_clear_groups(self, *, run: str | None = None) -> int:
        """Name every group clearly somebody's without asking, one receipt a person. How many faces.

        Only for the group's closest person, one with enough pictures of their own whom nobody
        else looks like. A
        group with a face whose name an Undo took off is never named here again. `run` names the
        pass on each receipt, as `rematch` does.
        """
        await self._require_enabled()
        await self.refresh_near()
        named = 0
        for person_id, piles in sorted((await self._clear_groups()).items()):
            landed = await self._name_clearly(
                person_id, await self._faces_to_name(piles, person_id)
            )
            if landed:
                await self._record_clear_groups(person_id, landed, run=run)
                named += len(landed)
        if named:
            log.info("faces.clear_groups_named", faces=named)
        return named

    async def _clear_groups(self) -> dict[str, list[str]]:
        """The groups over the naming line, by their closest person."""
        configured = await self.configuration()
        # Their own pictures alone, so somebody known by starters has none.
        held = await self._references_for(configured.groups, configured.recognizer)
        known, alike = held.counts, held.gallery.look_alikes
        # Their refusals are still moving, and the merge asks for a re-match when it is done.
        merging = set(held.going.values())
        closest: dict[str, Near] = {}
        for one in await self._store.near_rows():
            best = closest.get(one.pile_id)
            if best is None or (one.likeness, one.person_id) > (best.likeness, best.person_id):
                closest[one.pile_id] = one
        clear = [
            one
            for one in closest.values()
            if one.likeness >= tuning.GROUP_NAME
            and known.get(one.person_id, 0) >= tuning.STRONG_REFERENCES
            and one.person_id not in alike
            and one.person_id not in merging
        ]
        piles = [one.pile_id for one in clear]
        unnamed = await self._store.unnamed_of(piles)
        # No viewer: `all` counts every refusal, whoever may be shown the file.
        refused = await self._store.refusals_by_pile(piles, "", reveal=True)
        found: dict[str, list[str]] = {}
        for one in clear:
            said_no = refused.get((one.pile_id, one.person_id), Refusals()).all
            if said_no <= unnamed.get(one.pile_id, 0) * tuning.GROUP_REFUSED_SHARE:
                found.setdefault(one.person_id, []).append(one.pile_id)
        return found

    async def _faces_to_name(self, piles: Sequence[str], person_id: str) -> list[StoredTrack]:
        """The faces of these groups that take the name: none refused as her."""
        taken_back = await self._store.group_names_taken_back(person_id)
        refused = await self._store.refused_tracks(piles, person_id)
        return [
            track
            for tracks in (await self._store.tracks_in_piles(piles)).values()
            if not any(track.id in taken_back for track in tracks)
            for track in tracks
            if track.id not in refused
        ]

    async def _name_clearly(
        self, person_id: str, faces: Sequence[StoredTrack]
    ) -> list[StoredTrack]:
        """Put the name on these faces a page at a time. The faces it landed on."""
        landed: set[str] = set()
        pacer = PagePacer(_NAMED_FIRST_PAGE, most=_NAMED_PER_WRITE)
        start = 0
        while start < len(faces):
            if start:
                await sleep(pacer.pause)
            page = faces[start : start + pacer.size]
            start += len(page)
            with timed_writes() as held:
                landed |= await self._store.restate(
                    [
                        Ruling(
                            track_id=track.id,
                            was_person=None,
                            was=None,
                            person_id=person_id,
                            attribution=Attribution.MATCHED,
                            confidence=None,
                            named_by=NamedBy.GROUP,
                        )
                        for track in page
                    ]
                )
            pacer.held(held.ms)
        done = [track for track in faces if track.id in landed]
        await self._settle_all(sorted({track.asset_id for track in done}))
        return done

    async def _record_clear_groups(
        self, person_id: str, named: Sequence[StoredTrack], *, run: str | None
    ) -> None:
        """The receipt for one person's groups named by a pass."""
        name = await self._store.person_name(person_id)
        if self._recorder is None or name is None:
            return
        many = counted_faces(len(named))
        subjects: list[Subject] = [Subject(kind="person", id=person_id)]
        subjects += [
            Subject(kind="asset", id=asset_id)
            for asset_id in dict.fromkeys(track.asset_id for track in named)
        ]
        pictures = await self._store.own_reference_ids(person_id)
        async with self._store.database.write() as connection:
            announce(EVERY_ADMIN, About.LIBRARY)
            await self._recorder.record_on(
                connection,
                queue=IDENTIFIED_QUEUE,
                user_id=None,
                via=VIA_FACES,
                title=f"Sift named {many} as {name} from groups that looked like {name}",
                detail=(
                    f"Each group was compared as a whole with {len(pictures)} reference pictures "
                    f"of {name}. Undo takes the name off every face, and Sift names none of "
                    "the faces again without asking. No file is touched and nothing is deleted."
                ),
                payload=json.dumps(
                    {
                        "act": NAMED_FROM_GROUPS,
                        "person_id": person_id,
                        "track_ids": [track.id for track in named],
                        "reference_pictures": len(pictures),
                        # Which pictures: see `take_back_recognitions`.
                        "rested_on": pictures,
                        **({"run": run} if run else {}),
                        "link": {
                            "kind": "faces",
                            "id": person_id,
                            "words": many,
                            "href": faces_of_person(person_id, FACES_MATCHED),
                        },
                    }
                ),
                subjects=subjects,
                verb="linked",
                object=LedgerObject(kind="person", id=person_id, name=name),
            )
