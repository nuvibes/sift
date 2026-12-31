# SPDX-License-Identifier: AGPL-3.0-or-later
"""Grouping the faces nobody has named into piles of look-alikes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.slices.faces import clustering, regroup_asks, tuning
from sift.slices.faces.service_base import Configured, FaceServiceBase

log = get_logger(__name__)


def _piles_of(
    answer: Mapping[str, np.ndarray],
    track_ids: Sequence[str],
    rows: Sequence[int],
    previous_ids: Sequence[str],
) -> tuple[list[tuple[np.ndarray, list[str]]], dict[int, str]]:
    """A rebuild's answer as piles of faces, each with its middle, and the old pile each group
    keeps the identity of (position -> pile id). `rows` names the faces the answer counts in."""
    pending = [track_ids[at] for at in rows]
    members = answer["members"].tolist()
    made: list[tuple[np.ndarray, list[str]]] = []
    start = 0
    for position, size in enumerate(answer["sizes"].tolist()):
        made.append(
            (answer["middles"][position], [pending[at] for at in members[start : start + size]])
        )
        start += size
    kept_as = {int(now): previous_ids[int(was)] for now, was in answer["carried"].tolist()}
    return made, kept_as


class GroupingMixin(FaceServiceBase):
    """Building, and topping up, the piles of unnamed faces."""

    async def regroup(self, *, full: bool = False) -> int:
        """Pile up every appearance nobody has been attached to, leaving set-aside and hand-built
        piles alone.

        Incremental by default, so piles keep their identity; `full` re-clusters from scratch
        and keeps each rebuilt pile's nearest old identity (`carry_identities`).
        """
        await self._require_enabled()
        configured = await self.configuration()
        if not full:
            return await self._group_the_new(configured)
        # And the faces turned past the bar's angle, which are never grouped.
        kept = (
            await self._store.ignored_track_ids()
            | await self._store.by_hand_track_ids()
            | await self._store.turned_away(configured.bar.min_frontality)
        )
        unnamed = await self._store.unattributed_block(configured.recognizer)
        # A walk of every unnamed face, so in a thread, as the answer's unpacking is below.
        rows = await in_turn(
            lambda: [at for at, track_id in enumerate(unnamed.track_ids) if track_id not in kept]
        )
        if not rows:
            await self._store.replace_piles([])
            return 0

        previous_ids, previous = await self._store.open_piles_for_grouping()
        # In the preparation pool: from scratch this grows with the square of the faces, and the
        # middles and the identities are arithmetic over every one of them.
        answer = await regroup_asks.ask(
            regroup_asks.GROUPED,
            unnamed.vectors,
            {"previous": previous, "smallest": tuning.MIN_PILE_SIZE},
            rows=rows,
        )
        made, kept_as = await in_turn(_piles_of, answer, unnamed.track_ids, rows, previous_ids)
        await self._store.replace_piles(made, kept=kept_as)
        await self._store.weigh_piles()
        log.info("faces.regroup", piles=len(made), faces=len(rows), kept=len(kept_as))
        return len(made)

    async def _group_the_new(self, configured: Configured) -> int:
        """The incremental grouping: place the faces in no pile, and touch nothing else."""
        pile_ids, centroids = await self._store.open_piles_for_grouping()
        # A turned face is in no group: one name for a group would name it too.
        turned = await self._store.turned_away(configured.bar.min_frontality)
        loose = [
            one for one in await self._store.unpiled(configured.recognizer) if one[0] not in turned
        ]
        if not loose:
            await self._store.drop_empty_piles()
            return 0
        vectors = [vector for _, _, vector in loose]
        placed = await in_turn(clustering.nearest_piles, vectors, centroids)
        joined: dict[str, list[str]] = {}
        left: list[int] = []
        for position, at in enumerate(placed):
            if at is None:
                left.append(position)
            else:
                joined.setdefault(pile_ids[at], []).append(loose[position][0])
        await self._store.add_to_piles(joined)
        made: list[str] = []
        if left:
            # In the preparation pool, as a rebuild is; a group too small to show is not
            # written, and its faces wait for the next pass.
            answer = await regroup_asks.ask(
                regroup_asks.GROUPED,
                np.asarray([vectors[index] for index in left], dtype="<f4"),
                {
                    "previous": np.zeros((0, len(vectors[0])), dtype="<f4"),
                    "smallest": tuning.MIN_PILE_SIZE,
                },
            )
            members = answer["members"].tolist()
            groups: list[tuple[np.ndarray, list[str]]] = []
            start = 0
            for position, size in enumerate(answer["sizes"].tolist()):
                faces = [loose[left[at]][0] for at in members[start : start + size]]
                groups.append((answer["middles"][position], faces))
                start += size
            made = await self._store.add_piles(groups)
        await self._store.drop_empty_piles()
        await self._store.weigh_piles([*joined, *made])
        log.info(
            "faces.regroup.incremental",
            placed=len(loose) - len(left),
            joined=len(joined),
            made=len(made),
        )
        return len(joined) + len(made)
