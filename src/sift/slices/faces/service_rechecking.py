# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Mapping

from sift.kernel.access.sentences import counted_faces, the_faces
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.slices.faces import matching, recognize, tuning
from sift.slices.faces.models import AskedBy, Attribution, NamedBy
from sift.slices.faces.receipts import NO_LONGER_SURE, NOT_FOUND_AGAIN
from sift.slices.faces.service_base import Configured
from sift.slices.faces.service_taking_back import TakingBackMixin
from sift.slices.faces.store import NAMES_THE_FILE, Ruling
from sift.slices.faces.store_records import SetAside, SiftNamed

log = get_logger("sift.slices.faces.service_matching")

_NAMES_A_READ = 20_000

HOLDS_WITHIN = 0.05


def under_her_line(
    named: SiftNamed, gallery: matching.Gallery, counts: Mapping[str, int], setting: float
) -> list[tuple[int, float]]:
    import numpy as np

    if setting >= tuning.ALWAYS_ASK:
        return []
    rows = matching.rows_by_person(gallery)
    faces_of: dict[str, list[int]] = {}
    for at, person_id in enumerate(named.people):
        faces_of.setdefault(person_id, []).append(at)
    under: list[tuple[int, float]] = []
    for person_id, faces in faces_of.items():
        hers = rows.get(person_id)
        if hers is None or person_id in gallery.starters_only:
            continue
        pictures = gallery.vectors[hers]
        own = (named.vectors[faces] @ pictures.T).max(axis=1)
        line = tuning.bar_for(counts.get(person_id, 0), bar=setting) - HOLDS_WITHIN
        for position in np.flatnonzero(own < line).tolist():
            at = faces[position]
            if named.with_group[at]:
                packed = named.middles[at]
                if packed is None:
                    continue
                middle = np.asarray(recognize.unpack(packed), dtype=np.float32)
                if float((pictures @ middle).max()) >= tuning.GROUP_NAME - HOLDS_WITHIN:
                    continue
            under.append((at, float(own[position])))
    return sorted(under)


class RecheckingMixin(TakingBackMixin):
    async def _ask_about_names_again(self, configured: Configured) -> tuple[int, float]:
        started = time.perf_counter()
        held = await self._references_for(configured.groups, configured.recognizer)
        unsure = await self._names_no_longer_clear(configured, held.gallery, held.counts)
        await self._settle_all(
            sorted({asset_id for faces in unsure.values() for _track, asset_id, _sure in faces})
        )
        await self._record_no_longer_sure(unsure, rescanned=False)
        taken_back = sum(len(faces) for faces in unsure.values())
        return taken_back, time.perf_counter() - started

    async def say_which_names_went(self) -> int:
        recognizer = (await self.configuration()).recognizer
        held = await self._store.names_set_aside()
        if (
            not held
            or await self._store.count_measured_by_others(recognizer)
            or await self._store.references_measured_by_others(recognizer, limit=1)
        ):
            return 0
        live = await self._store.live_ids([one.track_id for one in held])
        now = await self._store.tracks(list(live.values()))
        refused = await self._store.rejections_of(list(now))
        unsure: dict[str, dict[str, SetAside]] = {}
        gone: dict[tuple[str, bool], dict[str, SetAside]] = {}
        for one in held:
            track = now.get(live[one.track_id])
            if track is None:
                gone.setdefault((one.person_id, one.picture_gone), {})[one.track_id] = one
            elif track.attribution not in NAMES_THE_FILE and one.person_id not in refused.get(
                track.id, ()
            ):
                unsure.setdefault(one.person_id, {})[track.id] = one
        for person_id, faces in sorted(unsure.items()):
            await self._record_not_named_again(person_id, faces)
        for (person_id, picture_gone), faces in sorted(gone.items()):
            await self._record_gone(person_id, faces, picture_gone=picture_gone)
        await self._store.let_go_of_set_aside(held)
        said = sum(len(faces) for faces in (*unsure.values(), *gone.values()))
        log.info("faces.names_after_a_switch", held=len(held), said=said)
        return said

    async def _record_not_named_again(self, person_id: str, faces: Mapping[str, SetAside]) -> None:
        name = await self._store.person_name(person_id)
        if name is None:
            return
        one = len(faces) == 1
        await self._record_moved(
            person_id,
            [(track_id, held.asset_id, None) for track_id, held in faces.items()],
            act=NO_LONGER_SURE,
            was=Attribution.MATCHED,
            title=f"Sift is no longer sure about {counted_faces(len(faces))} of {name}",
            detail=(
                f"Measured with the new recognition model, {the_faces(len(faces))} "
                f"{'is' if one else 'are'} not enough like {name} for Sift to be sure. Undo names "
                f"{the_faces(len(faces))} as {name} again. No files are changed or deleted."
            ),
        )

    async def _record_gone(
        self, person_id: str, faces: Mapping[str, SetAside], *, picture_gone: bool
    ) -> None:
        name = await self._store.person_name(person_id)
        if name is None:
            return
        many = counted_faces(len(faces))
        title, why = (
            (
                f"Sift removed {many} of {name} with no stored picture",
                "The new recognition model reads the stored picture of a face, and there was no "
                "picture to read.",
            )
            if picture_gone
            else (
                f"Sift didn't find {many} of {name} again",
                "A new scan found no face to put the name back on.",
            )
        )
        await self._record_moved(
            person_id,
            [(track_id, held.asset_id, None) for track_id, held in faces.items()],
            act=NOT_FOUND_AGAIN,
            was=Attribution.MATCHED,
            title=title,
            detail=f"{why} There's no Undo, because no face is left to name. No files are changed.",
        )

    async def _names_no_longer_clear(
        self, configured: Configured, gallery: matching.Gallery, counts: Mapping[str, int]
    ) -> dict[str, list[tuple[str, str, float | None]]]:
        unsure: dict[str, list[tuple[str, str, float | None]]] = {}
        after = ""
        while True:
            named = await self._store.names_sift_gave(
                configured.recognizer, after=after, most=_NAMES_A_READ
            )
            if not named.track_ids:
                break
            after = named.track_ids[-1]
            under = await in_turn(under_her_line, named, gallery, counts, configured.attach_above)
            if not under:
                continue
            filed = await self._store.filed_by_a_pass(named.asset_ids[at] for at, _own in under)
            fails = {
                named.track_ids[at]: (at, own)
                for at, own in under
                if own < tuning.CORROBORATED_CONFIDENCE - HOLDS_WITHIN
                or named.people[at] not in filed.get(named.asset_ids[at], ())
            }
            now = await self._store.tracks(list(fails))
            landed = await self._store.restate(
                [
                    Ruling(
                        track_id=track_id,
                        was_person=named.people[at],
                        was=Attribution.MATCHED,
                        person_id=named.people[at],
                        attribution=Attribution.SUGGESTED,
                        confidence=own,
                        asked_by=AskedBy.UNSURE,
                    )
                    for track_id, (at, own) in fails.items()
                    if track_id in now and now[track_id].named_by is not NamedBy.PERSON
                ]
            )
            for track_id in sorted(landed):
                at, _own = fails[track_id]
                unsure.setdefault(named.people[at], []).append(
                    (track_id, named.asset_ids[at], named.confidence[at])
                )
        if unsure:
            log.info(
                "faces.names_taken_back",
                people=len(unsure),
                faces=sum(len(faces) for faces in unsure.values()),
            )
        return unsure
