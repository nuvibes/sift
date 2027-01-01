# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from sift.kernel.access import Viewer
from sift.kernel.access.sentences import (
    FACES_CONFIRMED,
    FACES_MATCHED,
    FACES_WAITING,
    counted_faces,
    faces_of_person,
)
from sift.kernel.jobs import JobQueue
from sift.kernel.vocabulary import DISAGREEMENTS_QUEUE
from sift.kernel.workbench import (
    FACE,
    Band,
    Preview,
    Recorded,
    Reversal,
    Summary,
    Worded,
    payload_held,
)
from sift.slices.faces.jobs import ask_for_rematching
from sift.slices.faces.models import Attribution, NamedBy, ToCheckKind
from sift.slices.faces.refusing import run_refused_said
from sift.slices.faces.service import (
    AGREED_WITH_MATCHES,
    AGREED_WITH_PROPOSALS,
    FACE_QUEUE,
    IDENTIFIED_QUEUE,
    LEARNED_FROM,
    MADE_FOR_THIS,
    NAMED_FROM_GROUPS,
    NAMED_GROUPS,
    NO_LONGER_SURE,
    NOT_FOUND_AGAIN,
    ONE_FACE,
    REFUSED_FACES,
    REFUSED_GROUPS,
    STOPPED_ASKING,
    FaceService,
    Sighting,
    ToCheckView,
)
from sift.slices.faces.service_disagreements import filed_rows
from sift.slices.faces.service_showing_others import KEPT_BY_WORD
from sift.slices.faces.store_records import named_by_of
from sift.slices.faces.worded import identified_said, ignored_said

SUGGESTIONS = "faces"

DISAGREEMENTS = DISAGREEMENTS_QUEUE

TO_NAME = "faces-to-name"

PEOPLE_KNOWN = "known-people"

IGNORED = FACE_QUEUE

IDENTIFIED = IDENTIFIED_QUEUE

FACES_GROUP = "faces"

PREVIEW = 24


def _pile_href(pile_id: str) -> str:
    return f"/organize/{TO_NAME}/{pile_id}"


def _person_href(person_id: str, *, show: str = FACES_WAITING) -> str:
    return faces_of_person(person_id, show)


class _FaceQueue:
    name: str

    def __init__(self, service: FaceService) -> None:
        self._service = service

    async def available(self) -> bool:
        return await self._service.enabled()

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        try:
            recorded: Any = json.loads(payload)
            pile_id = str(recorded["pile_id"])
        except (ValueError, KeyError, TypeError):
            return ()
        found = await self._service.pile(viewer, pile_id, limit=PREVIEW, offset=0)
        if found is None:
            return ()
        group, _total = found
        where = _pile_href(pile_id)
        return tuple(
            Preview(kind=FACE, id=face.track_id, href=where)
            for face in group.faces[:PREVIEW]
            if not face.locked
        )


class SuggestionsQueue(_FaceQueue):
    name = SUGGESTIONS
    title = "Needs your input"
    band = Band.DECISION
    group = FACES_GROUP
    group_title = "Faces"
    purpose = "Make decisions about files Sift has processed using facial recognition."
    reversible = True

    async def survey(self, viewer: Viewer) -> Summary:
        items, total, _small = await self._service.to_check(
            viewer,
            kind=(ToCheckKind.PERSON, ToCheckKind.MAY_BE, ToCheckKind.PAIR),
            limit=PREVIEW,
            faces_per_card=1,
        )
        return Summary(
            name=SUGGESTIONS,
            title=self.title,
            verb="questions about faces",
            verb_one="question about faces",
            decision=(
                "Confirm faces that match People you've already named, or open a group to review"
                " each face."
            ),
            icon="person",
            count=total,
            advice=(
                "The best matches are at the top. Each answer helps Sift recognize that Person"
                " better."
            ),
            preview=tuple(
                shown
                for item in items[:PREVIEW]
                if (shown := _picture(item, _suggestion_href(item))) is not None
            ),
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False


def _drawn(item: ToCheckView) -> Sighting | None:
    return next((face for face in item.faces if not face.locked), None)


def _picture(item: ToCheckView, href: str | None) -> Preview | None:
    face = _drawn(item)
    return None if face is None else Preview(kind=FACE, id=face.track_id, href=href)


def _suggestion_href(item: ToCheckView) -> str:
    if item.kind is ToCheckKind.MAY_BE and item.groups:
        return _pile_href(item.groups[0].pile_id)
    if item.kind is ToCheckKind.PAIR:
        return f"/organize/{SUGGESTIONS}?from={quote(item.id)}"
    return _person_href(item.id)


class ToNameQueue(_FaceQueue):
    name = TO_NAME
    title = "Unnamed faces"
    band = Band.RECORD
    group = FACES_GROUP
    group_title = None
    purpose = None
    reversible = True

    async def survey(self, viewer: Viewer) -> Summary:
        items, total, _small = await self._service.to_check(
            viewer, kind=ToCheckKind.GROUP, limit=PREVIEW
        )
        return Summary(
            name=TO_NAME,
            title=self.title,
            verb="groups of faces to name",
            verb_one="group of faces to name",
            decision=(
                "Name a group of similar faces. Your answer applies to every face in the group."
            ),
            icon="group",
            count=total,
            advice=(
                "The largest group is first. Naming larger groups helps Sift the most, and"
                " smaller groups of the same Person then join automatically."
            ),
            preview=tuple(
                shown
                for item in items[:PREVIEW]
                if (shown := _picture(item, _pile_href(item.id))) is not None
            ),
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        recorded: Any = json.loads(payload)
        return await self._service.restore(str(recorded["pile_id"]))


class PeopleKnownQueue(_FaceQueue):
    name = PEOPLE_KNOWN
    title = "People"
    band = Band.RECORD
    group = FACES_GROUP
    group_title = None
    purpose = None
    reversible = True

    async def survey(self, viewer: Viewer) -> Summary:
        firsts, total = await self._service.known_people_preview(viewer, most=PREVIEW)
        return Summary(
            name=PEOPLE_KNOWN,
            title=self.title,
            verb="recognized People",
            verb_one="recognized Person",
            decision=(
                "Everyone Sift has faces for, with what you confirmed and what needs your input."
            ),
            icon="supervised_user_circle",
            count=total,
            preview=tuple(Preview(kind=FACE, id=track_id) for track_id in firsts),
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False


class DisagreementsRecords(_FaceQueue):
    group = FACES_GROUP
    name = DISAGREEMENTS
    reversible = True

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        read = filed_rows(payload)
        if read is None:
            return False
        person_id, rows = read
        person_id = (await self._service.people_kept_as([person_id])).get(person_id, person_id)
        if payload_held(payload).get("act") == KEPT_BY_WORD:
            return await self._service.give_filed_back(person_id, rows) > 0
        return await self._service.put_filed_back(person_id, rows) > 0


class IgnoredRecords(_FaceQueue):
    group = FACES_GROUP

    name = IGNORED
    reversible = True

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        recorded: Any = json.loads(payload)
        return await self._service.restore(str(recorded["pile_id"]))

    def worded(self, recorded: Recorded) -> Worded | None:
        return ignored_said(recorded)


def _unnamed_again(faces: int) -> str:
    return f"{counted_faces(faces)} {'is' if faces == 1 else 'are'} unnamed again"


def _ids(held: object) -> list[str]:
    return [str(one) for one in held] if isinstance(held, list) else []


async def _as_found_now(service: FaceService, recorded: dict[str, Any]) -> dict[str, Any]:
    lists = {
        key: _ids(recorded[key])
        for key in ("track_ids", "offered", "matched")
        if isinstance(recorded.get(key), list)
    }
    maps = [
        key
        for key in (
            "confidence",
            "attribution",
            "references",
            "named_before",
            "named_at",
            "named_by",
        )
        if isinstance(recorded.get(key), dict)
    ]
    keys = [str(one) for key in maps for one in recorded[key]]
    live = await service.live_ids([*(one for ids in lists.values() for one in ids), *keys])
    out = dict(recorded)
    for key, ids in lists.items():
        out[key] = [live.get(one, one) for one in ids]
    for key in maps:
        out[key] = {live.get(str(one), str(one)): value for one, value in recorded[key].items()}
    return out


async def _about_now(service: FaceService, recorded: dict[str, Any]) -> dict[str, Any]:
    person_id = str(recorded["person_id"])
    before = recorded.get("named_before")
    others = {
        str(track_id): was
        for track_id, was in (before.items() if isinstance(before, dict) else ())
        if isinstance(was, list) and was
    }
    kept = await service.people_kept_as({person_id, *(str(was[0]) for was in others.values())})
    if not kept:
        return recorded
    out = {**recorded, "person_id": kept.get(person_id, person_id)}
    if others:
        out["named_before"] = {
            track_id: [kept.get(str(was[0]), was[0]), *was[1:]] for track_id, was in others.items()
        }
    if person_id in kept:
        out.pop(MADE_FOR_THIS, None)
    return out


def _times(held: object) -> dict[str, int | None]:
    if not isinstance(held, dict):
        return {}
    return {str(one): at for one, at in held.items() if at is None or isinstance(at, int)}


def _givers(held: object) -> dict[str, NamedBy]:
    if not isinstance(held, dict):
        return {}
    said = {str(one): named_by_of(who) for one, who in held.items()}
    return {one: who for one, who in said.items() if who is not None}


_Was = tuple[
    dict[str, float | None], dict[str, str | None], dict[str, int | None], dict[str, NamedBy]
]


def _named_before(held: object) -> list[tuple[str, *_Was]]:
    if not isinstance(held, dict):
        return []
    by_person: dict[str, _Was] = {}
    for track_id, was in held.items():
        if not isinstance(was, list) or len(was) not in (3, 4, 5) or not isinstance(was[0], str):
            continue
        person_id, state, sure, *at = was
        sures, states, times, givers = by_person.setdefault(person_id, ({}, {}, {}, {}))
        sures[str(track_id)] = float(sure) if isinstance(sure, (int, float)) else None
        states[str(track_id)] = str(state) if isinstance(state, str) else None
        if at:
            times.update(_times({track_id: at[0]}))
        givers.update(_givers({track_id: at[-1]} if len(at) > 1 else None))
    return [(person_id, *was) for person_id, was in sorted(by_person.items())]


class IdentifiedRecords(_FaceQueue):
    group = FACES_GROUP

    name = IDENTIFIED
    reversible = True

    def __init__(self, service: FaceService, *, queue: JobQueue | None = None) -> None:
        super().__init__(service)
        self._queue = queue

    def is_final(self, payload: str) -> bool:
        return payload_held(payload).get("act") == NOT_FOUND_AGAIN

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        try:
            recorded: Any = json.loads(payload)
            person_id = str(recorded["person_id"])
            held = recorded["shown"] if "shown" in recorded else recorded["track_ids"]
            track_ids = [str(one) for one in held]
        except (ValueError, KeyError, TypeError):
            return ()
        act = recorded.get("act")
        nowhere = act in (REFUSED_FACES, STOPPED_ASKING, REFUSED_GROUPS, NOT_FOUND_AGAIN)
        if not nowhere:
            person_id = (await self._service.people_kept_as([person_id])).get(person_id, person_id)
        if nowhere:
            where = None
        elif act in (AGREED_WITH_MATCHES, AGREED_WITH_PROPOSALS, NAMED_GROUPS):
            where = _person_href(person_id, show=FACES_CONFIRMED)
        elif act == NO_LONGER_SURE:
            where = _person_href(person_id)
        else:
            where = _person_href(person_id, show=FACES_MATCHED)
        actionable = await self._service.touchable_faces(viewer, track_ids[:PREVIEW])
        return tuple(Preview(kind=FACE, id=track_id, href=where) for track_id in actionable.allowed)

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        if self.is_final(payload):
            return False
        try:
            recorded: Any = json.loads(payload)
            recorded = await self._service.with_its_faces(receipt_id, recorded)
            str(recorded["person_id"])
            track_ids = [str(one) for one in recorded["track_ids"]]
        except (ValueError, KeyError, TypeError):
            return False
        named = track_ids
        recorded = await _as_found_now(self._service, recorded)
        recorded = await _about_now(self._service, recorded)
        person_id = str(recorded["person_id"])
        track_ids = [str(one) for one in recorded["track_ids"]]
        pictures = set(await self._service.own_reference_ids(person_id))
        if recorded.get(MADE_FOR_THIS) is True:
            await self._service.about_to_undo_made(person_id)
        back = await self._reverse_act(recorded, person_id, track_ids)
        moved = back > 0
        said = _unnamed_again(back) if recorded.get("act") == NAMED_FROM_GROUPS else None
        put_back = 0
        if moved and recorded.get("act") in (REFUSED_FACES, REFUSED_GROUPS):
            put_back = await self._service.put_back_what_a_no_took(receipt_id, person_id, named)
        cover = recorded.get("cover")
        starters = recorded.get("starters")
        proposals = recorded.get("proposals")
        if await self._service.take_back_what_it_taught(
            viewer,
            person_id,
            cover=cover if isinstance(cover, str) else None,
            starters=[str(one) for one in starters] if isinstance(starters, list) else [],
            proposals=[str(one) for one in proposals] if isinstance(proposals, list) else [],
        ):
            moved = True
        removed = pictures - set(await self._service.own_reference_ids(person_id))
        along, _faces = await self._service.take_back_recognitions(
            person_id, removed, since=receipt_id
        )
        own = [*track_ids, *_ids(recorded.get("offered")), *_ids(recorded.get("matched"))]
        if removed and await self._service.return_questions(person_id, leaving=own):
            moved = True
        if self._queue is not None and (removed or put_back):
            await ask_for_rematching(self._queue)
        if moved and recorded.get(MADE_FOR_THIS) is True:
            said = await self._service.let_go_of_made(person_id) or said
        if along or (moved and said):
            return Reversal(put_back=1, of=1, said=said if moved else None, along=tuple(along))
        return moved or await self._named_again(recorded, track_ids)

    async def _named_again(self, recorded: dict[str, Any], track_ids: list[str]) -> bool | Reversal:
        if recorded.get("act") != NO_LONGER_SURE:
            return False
        carrying = await self._service.named_among(track_ids)
        if not carrying or carrying != len(track_ids):
            return False
        one = carrying == 1
        return Reversal(
            put_back=0,
            of=1,
            said=f"The {'face has' if one else 'faces have'} been named again since.",
        )

    async def _reverse_act(
        self, recorded: dict[str, Any], person_id: str, track_ids: list[str]
    ) -> int:
        act = recorded.get("act")
        kept_ids = recorded.get("references")
        made: dict[str, list[str]] | None = (
            {
                str(one): [str(row) for row in rows]
                for one, rows in kept_ids.items()
                if isinstance(rows, list)
            }
            if isinstance(kept_ids, dict)
            else None
        )
        if act == REFUSED_FACES:
            kept = recorded.get("confidence")
            held: dict[str, float | None] = (
                {str(one): value for one, value in kept.items()}
                if isinstance(kept, dict) and kept
                else dict.fromkeys(track_ids)
            )
            states = recorded.get("attribution")
            was: dict[str, str | None] = (
                {str(one): (None if value is None else str(value)) for one, value in states.items()}
                if isinstance(states, dict)
                else {}
            )
            when = _times(recorded.get("named_at"))
            givers = _givers(recorded.get("named_by"))
            return int(await self._service.unreject(person_id, held, was, when, givers) > 0)
        if act in (AGREED_WITH_MATCHES, AGREED_WITH_PROPOSALS):
            return int(await self._reverse_agreement(recorded, act, person_id, track_ids, made))
        if act == NAMED_FROM_GROUPS:
            return await self._service.unname_groups(person_id, [], matched=track_ids)
        if act == LEARNED_FROM:
            return await self._service.forget_learned(person_id, _ids(recorded.get("learned")))
        if act == NAMED_GROUPS:
            back = await self._service.unname_groups(
                person_id,
                track_ids,
                _ids(recorded.get("offered")),
                matched=_ids(recorded.get("matched")),
                made=made,
            )
            before = recorded.get("named_before")
            for other, sure, was, when, givers in _named_before(before):
                back += await self._service.unreject(other, sure, was, when, givers)
            return int(back > 0)
        if act == REFUSED_GROUPS:
            reopen = not recorded.get(ONE_FACE)
            return int(await self._service.unrefuse_groups(person_id, track_ids, reopen=reopen) > 0)
        if act in (STOPPED_ASKING, NO_LONGER_SURE):
            kept = recorded.get("confidence")
            asked: dict[str, float | None] = (
                {str(one): value for one, value in kept.items()}
                if isinstance(kept, dict) and kept
                else dict.fromkeys(track_ids)
            )
            if act == NO_LONGER_SURE:
                return int(await self._service.name_as_before(person_id, asked) > 0)
            return int(await self._service.ask_again(person_id, asked) > 0)
        states = recorded.get("attribution")
        numbers = recorded.get("confidence")
        was_asked: dict[str, float | None] = (
            {
                str(one): (numbers.get(one) if isinstance(numbers, dict) else None)
                for one, value in states.items()
                if value == Attribution.SUGGESTED.value
            }
            if isinstance(states, dict)
            else {}
        )
        return int(await self._service.unmatch(track_ids, person_id, was_asked=was_asked) > 0)

    async def _reverse_agreement(
        self,
        recorded: dict[str, Any],
        act: object,
        person_id: str,
        track_ids: list[str],
        made: dict[str, list[str]] | None,
    ) -> bool:
        agreed = recorded.get("confidence")
        sure: dict[str, float | None] = (
            {str(one): value for one, value in agreed.items()}
            if isinstance(agreed, dict) and agreed
            else dict.fromkeys(track_ids)
        )
        back = await self._service.unconfirm_matches(
            person_id,
            sure,
            back_to=(
                Attribution.SUGGESTED if act == AGREED_WITH_PROPOSALS else Attribution.MATCHED
            ),
            made=made,
            named_at=_times(recorded.get("named_at")),
            named_by=_givers(recorded.get("named_by")),
        )
        offered = recorded.get("offered")
        if isinstance(offered, list) and offered:
            back += await self._service.unname_groups(person_id, [], [str(one) for one in offered])
        return back > 0

    def worded(self, recorded: Recorded) -> Worded | None:
        return run_refused_said(recorded) or identified_said(recorded)
