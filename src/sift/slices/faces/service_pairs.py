# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two people whose pictures are alike, asked about once: "Are X and Y the same person?" Yes is the
merge every other screen uses, so only the No is kept here. Nothing in the matching reads it."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Collection

from sift.kernel.access import PersonSuggestion, Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.ids import new_id
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import DOER, Named, Preview, Recorded, Worded
from sift.slices.faces import tuning
from sift.slices.faces.matching import AlikePair, look_alikes
from sift.slices.faces.models import Attribution, ToCheckKind
from sift.slices.faces.receipts import DIFFERENT_PEOPLE_QUEUE
from sift.slices.faces.search import kept
from sift.slices.faces.service_decisions import RunAnswered
from sift.slices.faces.service_identified import IdentifiedMixin, _KnownCard
from sift.slices.faces.service_may_be import AlikePerson, ToCheckView
from sift.slices.faces.service_visibility import Sighting

#: The faces that show who somebody is, the surest name first: never one Sift only asks about.
_SHOWN_AS = (Attribution.CONFIRMED, Attribution.MATCHED)

_Offered = tuple[PersonSuggestion, PersonSuggestion, float]


def pair_key(person_id: str, other_person_id: str) -> str:
    """A pair's own id on the review list, the same whichever way it is asked."""
    return ":".join(sorted((person_id, other_person_id)))


class PairsMixin(IdentifiedMixin):
    """The pairs a viewer is asked about, the No over one, and whom a person looks like."""

    async def _alike(self, viewer: Viewer, wanted: Callable[[AlikePair], bool]) -> list[_Offered]:
        """The `wanted` pairs of people who look alike, the most alike first, where this viewer
        may be shown both; a pair with one of them held back is absent."""
        configured = await self.configuration()
        gallery = await self._gallery_for(configured.groups, configured.recognizer)
        pairs = [pair for pair in gallery.alike_pairs if wanted(pair)]
        named = await self._repository.visible_people(viewer, sorted(look_alikes(pairs)))
        return [
            (named[pair.person_id], named[pair.other_person_id], pair.likeness)
            for pair in pairs
            if pair.person_id in named and pair.other_person_id in named
        ]

    async def pairs_to_check(
        self,
        viewer: Viewer,
        *,
        limit: int | None,
        offset: int,
        faces_per_card: int,
        who: frozenset[str] | None = None,
    ) -> tuple[list[ToCheckView], int]:
        """The pairs nobody has answered, the most alike first: a page and their total. A search
        keeps a pair that names either."""
        answered = await self._store.answered_pairs()

        def waits(pair: AlikePair) -> bool:
            both = (pair.person_id, pair.other_person_id)
            asked = pair.likeness >= tuning.SAME_PERSON_ASK and both not in answered
            return asked and any(kept(who, one) for one in both)

        waiting = await self._alike(viewer, waits)
        begin = max(0, offset)
        page = waiting[begin : None if limit is None else begin + max(0, limit)]
        faces = await self._shown_as(
            viewer, [person for pair in page for person in pair[:2]], each=(faces_per_card + 1) // 2
        )
        return [
            ToCheckView(
                kind=ToCheckKind.PAIR,
                id=pair_key(one.id, other.id),
                size=1,
                # The first who has a face, for a reader that draws a card by its first face.
                faces=faces[one.id] or faces[other.id],
                best=likeness,
                alike=(AlikePerson(one, faces[one.id]), AlikePerson(other, faces[other.id])),
            )
            for one, other, likeness in page
        ], len(waiting)

    async def _shown_as(
        self, viewer: Viewer, people: Collection[PersonSuggestion], *, each: int
    ) -> dict[str, list[Sighting]]:
        """The first `each` faces named as each of these people that this viewer is shown."""
        faces: dict[str, list[Sighting]] = {person.id: [] for person in people}
        if not faces or each <= 0:
            return faces
        names: dict[str, str | None] = {person.id: person.name for person in people}
        bands = await self._store.face_bands(
            viewer.id, revealed=self._repository.reveals_named_rows(viewer)
        )
        for attribution in _SHOWN_AS:
            cards = [
                _KnownCard(person_id, names[person_id], (person_id,), {attribution: counted})
                for person_id, found in faces.items()
                if len(found) < each
                and (counted := bands.get(person_id, {}).get(attribution.value, 0))
            ]
            drawn = await self._card_faces(
                viewer, cards, attribution=attribution, each=each, names=names, marked=False
            )
            for card in cards:
                faces[str(card.person_id)] += [
                    face for face in drawn.get(card.person_id, []) if not face.locked
                ]
        return {person_id: found[:each] for person_id, found in faces.items()}

    async def also_alike(
        self, viewer: Viewer, person_ids: Collection[str]
    ) -> dict[str, PersonSuggestion]:
        """Of these people, whom each looks most like of the others this viewer may be shown. An
        answer that the two are different people does not change who they look like."""
        found: dict[str, PersonSuggestion] = {}

        def names_one(pair: AlikePair) -> bool:
            return pair.person_id in person_ids or pair.other_person_id in person_ids

        for one, other, _likeness in await self._alike(viewer, names_one):
            for person, like in ((one, other), (other, one)):
                if person.id in person_ids:
                    found.setdefault(person.id, like)
        return found

    async def say_different(
        self, viewer: Viewer, person_id: str, other_person_id: str
    ) -> RunAnswered:
        """No: these two are different people, kept with one receipt and never asked again while
        it stands. Nothing changed where that is already the answer, or where this viewer may not
        be told of one of them."""
        await self._require_enabled()
        named = await self._repository.visible_people(viewer, [person_id, other_person_id])
        if len(named) != 2:
            return RunAnswered(changed=0)
        first, second = sorted(named)
        answer_id = new_id()
        async with self._store.database.write() as connection:
            if not await self._store.keep_different_on(
                connection, answer_id, (first, second), by=viewer.id, now=int(time.time())
            ):
                return RunAnswered(changed=0)
            announce(EVERY_ADMIN, About.LIBRARY)
            receipt = ""
            if self._recorder is not None:
                asked = (person_id, other_person_id)
                receipt = await self._recorder.record_on(
                    connection,
                    queue=DIFFERENT_PEOPLE_QUEUE,
                    user_id=viewer.id,
                    title="You said {} and {} are different people".format(
                        *(named[one].name for one in asked)
                    ),
                    detail="Sift won't ask about these two people again. Undo makes Sift ask again.",
                    payload=json.dumps({"answer_id": answer_id, "people": asked}),
                    subjects=[Subject(kind="person", id=one) for one in asked],
                )
        return RunAnswered(changed=1, decision_id=receipt)

    async def forget_different(self, answer_id: str) -> bool:
        """Undo a No: the two may be asked about again. False where the answer has gone."""
        async with self._store.database.write() as connection:
            forgotten = await self._store.forget_pair_answer_on(connection, answer_id)
            if forgotten:
                announce(EVERY_ADMIN, About.LIBRARY)
        return forgotten

    async def has_pictures_of(self, person_id: str) -> bool:
        """Whether Sift holds any reference picture of them, by any model."""
        await self._require_enabled()
        return not await self._store.without_references([person_id])


class DifferentPeopleRecords:
    """How "different people" is said in History and taken back."""

    name = DIFFERENT_PEOPLE_QUEUE
    group = "faces"
    reversible = True

    def __init__(self, service: PairsMixin) -> None:
        self._service = service

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """Nothing: the line names both people, and each name has its picture."""
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        """Forget the answer, found by its own id: one of the two may have been merged since."""
        return await self._service.forget_different(str(json.loads(payload)["answer_id"]))

    def worded(self, recorded: Recorded) -> Worded | None:
        """ "You said <person> and <person> are different people"."""
        people = recorded.held().get("people")
        if not isinstance(people, list) or len(people) != 2:
            return None
        one, other = (Named(kind="person", id=str(person)) for person in people)
        return Worded(
            said=(DOER, " said ", one, " and ", other, " are different people"),
            more=(recorded.detail,) if recorded.detail else (),
        )
