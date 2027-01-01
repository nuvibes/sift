# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from asyncio import sleep
from collections.abc import Collection, Mapping, Sequence

from sift.kernel.access import Viewer
from sift.kernel.access.sentences import (
    FACES_MATCHED,
    faces_of_person,
    learning_run,
    the_faces,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db_writer import PRESS_FIRST_PAGE, PagePacer
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_FACES, Subject
from sift.kernel.workbench import DOER, Named, Piece, Preview, Recorded, Worded
from sift.slices.faces import tuning
from sift.slices.faces.models import Attribution, Vector
from sift.slices.faces.receipts import IDENTIFIED_QUEUE, LEARNED_FROM
from sift.slices.faces.service_base import Configured
from sift.slices.faces.service_grouping import GroupingMixin

log = get_logger(__name__)

_LEARNED_PER_WRITE = 200

PICKS_RETIRED_QUEUE = "picks-retired"


def _learned_words(
    person_id: str, name: str, pairs: Sequence[tuple[str, str, float]], given: int
) -> tuple[str, dict[str, str], str]:
    one = len(pairs) == 1
    many = "1 face" if one else f"{len(pairs):,} faces"
    title = f"Sift added {many} to the reference pictures of {name}"
    link = {
        "kind": "faces",
        "id": person_id,
        "words": many,
        "href": faces_of_person(person_id, FACES_MATCHED),
    }
    faces = the_faces(len(pairs))
    detail = (
        f"{'The' if one else 'Each'} face was recognized at "
        f"{round(tuning.LEARNING_CONFIDENCE * 100)}% or more, and "
        f"{'1 reference picture' if given == 1 else f'{given:,} reference pictures'} of {name} "
        f"{'was' if given == 1 else 'were'} added or confirmed by people. Undo removes {faces} "
        "from the reference pictures and clears no name. "
        "No files are changed or deleted."
    )
    return title, link, detail


def _matched_payload(
    person_id: str,
    pairs: Sequence[tuple[str, str, float]],
    *,
    known_by: int,
    rested_on: list[str],
    link: dict[str, str] | None,
    asked_here: Mapping[str, float | None] | None,
    learned: Collection[str] | None = None,
    run: str | None = None,
) -> str:
    return json.dumps(
        {
            "person_id": person_id,
            "track_ids": [track for track, _asset, _sure in pairs],
            "reference_pictures": known_by,
            "rested_on": rested_on,
            **({} if learned is None else {"act": LEARNED_FROM, "learned": sorted(learned)}),
            **({"link": link} if link else {}),
            **({"run": run} if run else {}),
            **(
                {}
                if asked_here is None
                else {
                    "attribution": {
                        track: (Attribution.SUGGESTED.value if track in asked_here else None)
                        for track, _asset, _sure in pairs
                    },
                    "confidence": {track: asked_here.get(track) for track, _asset, _sure in pairs},
                }
            ),
        }
    )


class LearningMixin(GroupingMixin):
    async def learn_from_recognitions(
        self, given: Mapping[str, int], configured: Configured, *, run: str | None = None
    ) -> int:
        await self.settle_picks()
        learned = 0
        line = configured.bar.min_frontality
        pacer = PagePacer(PRESS_FIRST_PAGE, most=_LEARNED_PER_WRITE)
        unlearned = await self._store.files_unlearned()
        for person_id, pictures in sorted(given.items()):
            if pictures < tuning.LEARNING_REFERENCES:
                continue
            passed = unlearned.get(person_id, ())
            candidates = [
                one
                for one in await self._store.recognitions_to_learn(
                    person_id, recognizer=configured.recognizer, at_least=tuning.LEARNING_CONFIDENCE
                )
                if one[1] not in passed
            ]
            if not candidates:
                continue
            found = await self._store.faces_of_many([track for track, _asset, _sure in candidates])
            rows: list[tuple[str, str, Vector, float, bytes, int | None]] = []
            for track_id, asset_id, _sure in candidates:
                for face in sorted(found.get(track_id, []), key=lambda one: -one.quality):
                    if face.turned(line):
                        continue
                    crop = await self._store.picture_bytes(face.crop_path)
                    if crop is None:
                        continue
                    pixels = face.box.long_side if face.pixels is None else face.pixels
                    rows.append((track_id, asset_id, face.vector, face.quality, crop, pixels))
                    break
            made: dict[str, str] = {}
            at = 0
            while at < len(rows):
                await sleep(pacer.pause)
                page = rows[at : at + pacer.size]
                at += len(page)
                made |= await self._store.add_recognized_references(
                    person_id, page, recognizer=configured.recognizer, pacer=pacer
                )
            if not made:
                continue
            filed = [one for one in candidates if one[0] in made]
            await self._record_learned(
                person_id, filed, given=pictures, made=set(made.values()), run=run
            )
            learned += len(made)
            log.info("faces.references_learned", person_id=person_id, faces=len(made))
        return learned

    async def _record_learned(
        self,
        person_id: str,
        pairs: Sequence[tuple[str, str, float]],
        *,
        given: int,
        made: Collection[str],
        run: str | None = None,
    ) -> None:
        if self._recorder is None:
            return
        name = await self._store.person_name(person_id)
        if name is None:  # pragma: no cover
            return
        title, link, detail = _learned_words(person_id, name, pairs, given)
        subjects: list[Subject] = [Subject(kind="person", id=person_id)]
        subjects += [
            Subject(kind="asset", id=asset_id)
            for asset_id in dict.fromkeys(asset_id for _track, asset_id, _sure in pairs)
        ]
        async with self._store.database.write() as connection:
            rested_on = [
                one for one in await self._store.own_reference_ids(person_id) if one not in made
            ]
            await self._recorder.record_on(
                connection,
                queue=IDENTIFIED_QUEUE,
                user_id=None,
                via=VIA_FACES,
                title=title,
                detail=detail,
                payload=_matched_payload(
                    person_id,
                    pairs,
                    known_by=len(rested_on),
                    rested_on=rested_on,
                    link=link,
                    asked_here=None,
                    learned=made,
                    run=learning_run(run),
                ),
                subjects=subjects,
                verb="linked",
                object=LedgerObject(kind="person", id=person_id, name=name),
            )

    async def settle_picks(self) -> int:
        gone = 0
        for person_id, over in await self._store.picks_over_cap():
            name = await self._store.person_name(person_id) or "a deleted Person"
            async with self._store.database.write() as connection:
                taken = await self._store.retire_picks_on(connection, person_id, over)
                if taken and self._recorder is not None:
                    many = "1 face" if len(taken) == 1 else f"{len(taken):,} faces"
                    await self._recorder.record_on(
                        connection,
                        queue=PICKS_RETIRED_QUEUE,
                        user_id=None,
                        via=VIA_FACES,
                        title=f"Sift removed {many} from the reference pictures of {name}",
                        detail="Sift never learns from more recognized faces than reference "
                        "pictures you added or confirmed. The faces keep the name, and no files "
                        "are changed.",
                        payload=json.dumps({"person_id": person_id, "references": list(taken)}),
                        subjects=[Subject(kind="person", id=person_id)],
                    )
                if taken:
                    announce(EVERY_ADMIN, About.LIBRARY)
            gone += len(taken)
            log.info("faces.picks_retired", person_id=person_id, faces=len(taken))
        return gone


class RetiredPickRecords:
    name = PICKS_RETIRED_QUEUE
    reversible = False

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False

    def worded(self, recorded: Recorded) -> Worded | None:
        held = recorded.held()
        person, references = held.get("person_id"), held.get("references")
        if not isinstance(person, str) or not isinstance(references, list) or not references:
            return None
        many = "1 face" if len(references) == 1 else f"{len(references):,} faces"
        more: tuple[Piece, ...] = (recorded.detail,) if recorded.detail else ()
        return Worded(
            said=(
                DOER,
                f" removed {many} from the reference pictures of ",
                Named(kind="person", id=person),
            ),
            more=more,
        )
