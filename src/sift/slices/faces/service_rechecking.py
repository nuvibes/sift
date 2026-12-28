# SPDX-License-Identifier: AGPL-3.0-or-later
"""A re-match's look at the names Sift gave: one that no longer clears the rule that gave it
becomes a question, once."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping

from sift.kernel.log import get_logger
from sift.slices.faces import matching, recognize, tuning
from sift.slices.faces.models import AskedBy, Attribution, NamedBy
from sift.slices.faces.service_base import Configured
from sift.slices.faces.service_taking_back import TakingBackMixin
from sift.slices.faces.store import Ruling
from sift.slices.faces.store_records import SiftNamed

log = get_logger("sift.slices.faces.service_matching")

#: How many of Sift's names one read holds: about 40 MB of descriptions.
_NAMES_A_READ = 20_000

#: How far under the line that gave a name a face may sit and keep it. A person's pictures move
#: by a few hundredths whenever Sift learns; without the gap one pass names a face at the line
#: and the next asks about it.
HOLDS_WITHIN = 0.05


def under_her_line(
    named: SiftNamed, gallery: matching.Gallery, counts: Mapping[str, int], setting: float
) -> list[tuple[int, float]]:
    """The rows of `named` whose face is well under her own line today (`HOLDS_WITHIN`), each
    with its likeness to her.

    Her line is `tuning.bar_for` with no look-alike counted: two people alike are asked about once,
    as a pair. Left standing: everybody where a match may only ask (`ALWAYS_ASK`, starters alone),
    anybody with no picture this model described, and a face named with its group while the
    group's middle is still near `tuning.GROUP_NAME` or the group is gone.
    """
    # Imported here: the face service names numpy only for signatures.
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
    """Asking about a name of Sift's own that its rule no longer gives."""

    async def _ask_about_names_again(self, configured: Configured) -> tuple[int, float]:
        """Step 4 of a re-match: the names that no longer hold become questions, on one receipt a
        person. How many, and the seconds it took. Read after the pass has learned, so a name is
        judged by the pictures the next pass will compare with."""
        started = time.perf_counter()
        held = await self._references_for(configured.groups, configured.recognizer)
        unsure = await self._names_no_longer_clear(configured, held.gallery, held.counts)
        await self._settle_all(
            sorted({asset_id for faces in unsure.values() for _track, asset_id, _sure in faces})
        )
        await self._record_no_longer_sure(unsure, rescanned=False)
        taken_back = sum(len(faces) for faces in unsure.values())
        return taken_back, time.perf_counter() - started

    async def _names_no_longer_clear(
        self, configured: Configured, gallery: matching.Gallery, counts: Mapping[str, int]
    ) -> dict[str, list[tuple[str, str, float | None]]]:
        """Every face Sift named, against the rule that named it.

        The rule is the one a face arriving today meets: `tuning.CORROBORATED_CONFIDENCE` where
        a pass filed the file under her, her own line otherwise (`under_her_line`). One well
        under it becomes a question `AskedBy.UNSURE`, which no re-match names or withdraws, so a
        face is taken back once. Never a name somebody gave. Returns per person the face, its
        file and the confidence it was named at: what `_record_no_longer_sure` writes down.
        """
        unsure: dict[str, list[tuple[str, str, float | None]]] = {}
        after = ""
        while True:
            named = await self._store.names_sift_gave(
                configured.recognizer, after=after, most=_NAMES_A_READ
            )
            if not named.track_ids:
                break
            after = named.track_ids[-1]
            under = await asyncio.to_thread(
                under_her_line, named, gallery, counts, configured.attach_above
            )
            if not under:
                continue
            filed = await self._store.filed_by_a_pass(named.asset_ids[at] for at, _own in under)
            fails = {
                named.track_ids[at]: (at, own)
                for at, own in under
                if own < tuning.CORROBORATED_CONFIDENCE - HOLDS_WITHIN
                or named.people[at] not in filed.get(named.asset_ids[at], ())
            }
            # Read again beside the write: a name somebody gave meanwhile is theirs.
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
