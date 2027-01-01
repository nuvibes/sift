# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sift.kernel.access import PersonSuggestion, Viewer
from sift.kernel.access.sentences import counted_faces
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.content import TreeReads
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.kernel.vocabulary import (
    FACE_SAID_NO,
    FACE_SAID_YES,
    RECEIPT_FACES,
    Subject,
)
from sift.slices.faces import matching, tuning
from sift.slices.faces.models import AskedBy, Attribution, PileStatus, ToCheckKind, Vector
from sift.slices.faces.receipts import (
    IDENTIFIED_QUEUE,
    MADE_FOR_THIS,
    NAMED_GROUPS,
    REFUSED_GROUPS,
)
from sift.slices.faces.search import searched_page
from sift.slices.faces.service_base import _face_answered
from sift.slices.faces.service_decisions import DecisionsMixin, RunAnswered, Taken, Taught
from sift.slices.faces.service_grouping import GroupingMixin
from sift.slices.faces.service_visibility import Sighting, VisibilityMixin
from sift.slices.faces.store import Ruling, StoredTrack
from sift.slices.faces.store_kept import Near, Refusals

if TYPE_CHECKING:
    pass

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class AlikePerson:
    person: PersonSuggestion
    faces: Sequence[Sighting] = ()


@dataclass(frozen=True, slots=True)
class ToCheckView:
    kind: ToCheckKind
    id: str
    size: int
    faces: tuple[Sighting, ...] | list[Sighting]
    person_name: str | None = None
    best: float | None = None
    status: PileStatus | None = None
    person_id: str | None = None
    groups: tuple[GroupMayBe, ...] = ()
    asked: Mapping[AskedBy, int] = field(default_factory=dict)
    also_like: PersonSuggestion | None = None
    alike: tuple[AlikePerson, ...] = ()


LIKENESS_REASON = "likeness"
STARTER_REASON = "stash-box"


@dataclass(frozen=True, slots=True)
class GroupReason:
    kind: str
    folder_id: str | None = None
    folder_name: str | None = None
    in_folder: int | None = None
    group_files: int | None = None
    box_names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GroupMayBe:
    pile_id: str
    size: int
    likeness: float | None
    ticked: bool
    faces: tuple[Sighting, ...] | list[Sighting]
    reasons: tuple[GroupReason, ...]


@dataclass(slots=True)
class _MayBe:
    pile_id: str
    likeness: float | None
    reasons: list[GroupReason]
    faces: list[StoredTrack]
    size: int = 0


def _closeness(
    gallery: matching.Gallery, middles: Sequence[Vector]
) -> tuple[tuple[str, ...], list[list[float]]]:
    import numpy as np

    rows = matching.rows_by_person(gallery)
    people = tuple(rows)
    if not middles or not people:
        return people, [[] for _middle in middles]
    scores = np.asarray(middles, dtype=np.float32) @ gallery.vectors.T
    best = np.stack([scores[:, rows[person]].max(axis=1) for person in people], axis=1)
    return people, best.tolist()


_MEASURED_REASONS = frozenset({LIKENESS_REASON, STARTER_REASON})


def _ticked(group: _MayBe) -> bool:
    if any(reason.kind not in _MEASURED_REASONS for reason in group.reasons):
        return True
    return group.likeness is not None and group.likeness >= tuning.GROUP_TICK


def _closest_first(group: _MayBe) -> tuple[float, int, str]:
    return (
        -(group.likeness if group.likeness is not None else -2.0),
        -group.size,
        group.pile_id,
    )


@dataclass(frozen=True, slots=True)
class GroupProposalView:
    person_id: str
    person_name: str
    reason: str
    folder_id: str
    folder_name: str
    in_folder: int
    group_files: int


def _person_of(card: tuple[str, str, list[_MayBe]]) -> str:
    return card[0]


class MayBeMixin(DecisionsMixin, GroupingMixin, VisibilityMixin):
    async def groups_that_may_be(
        self,
        viewer: Viewer,
        *,
        limit: int | None,
        offset: int,
        faces_per_group: int = tuning.FACES_PER_GROUP,
        who: frozenset[str] | None = None,
    ) -> tuple[list[ToCheckView], int]:
        if not await self.enabled():
            return [], 0
        cards = await self._may_be_cards(viewer)
        window, total = searched_page(
            cards, who, _person_of, offset=offset, limit=None if limit is None else max(0, limit)
        )
        drawing = {
            (one.pile_id, person_id): one
            for person_id, _name, groups in window
            for one in groups[: tuning.GROUPS_PER_CARD]
        }
        shown = await self._faces_drawn(viewer, drawing, each=max(0, faces_per_group))
        moments = await self._store.picture_moments(
            [track.id for one in drawing.values() for track in one.faces]
        )
        views: list[ToCheckView] = []
        for person_id, name, groups in window:
            drawn: list[GroupMayBe] = []
            for one in groups[: tuning.GROUPS_PER_CARD]:
                faces = [
                    await self._sighting(
                        viewer, track, moments=moments, locked=shown.get(track.asset_id, False)
                    )
                    for track in one.faces
                ]
                drawn.append(
                    GroupMayBe(
                        pile_id=one.pile_id,
                        size=one.size,
                        likeness=one.likeness,
                        ticked=_ticked(one),
                        faces=faces,
                        reasons=tuple(one.reasons),
                    )
                )
            views.append(
                ToCheckView(
                    kind=ToCheckKind.MAY_BE,
                    id=person_id,
                    size=sum(group.size for group in drawn),
                    faces=[group.faces[0] for group in drawn if group.faces],
                    person_name=name,
                    best=next((one.likeness for one in groups if one.likeness is not None), None),
                    groups=tuple(drawn),
                )
            )
        return views, total

    async def _faces_drawn(
        self, viewer: Viewer, groups: Mapping[tuple[str, str], _MayBe], *, each: int
    ) -> dict[str, bool]:
        if each <= 0:
            return {}
        heads = await self._store.faces_asked(list(groups), each=each)
        shown = await self._shown_of(
            viewer, [track.asset_id for tracks in heads.values() for track in tracks]
        )
        short = [
            pair
            for pair, one in groups.items()
            if sum(track.asset_id in shown for track in heads[pair]) < min(each, one.size)
        ]
        if short:
            whole = await self._store.faces_asked(short)
            heads.update(whole)
            shown.update(
                await self._shown_of(
                    viewer, [track.asset_id for tracks in whole.values() for track in tracks]
                )
            )
        for pair, one in groups.items():
            one.faces = [track for track in heads[pair] if track.asset_id in shown][:each]
        return shown

    async def _may_be_cards(
        self, viewer: Viewer, *, only: str | None = None, answering: bool = False
    ) -> list[tuple[str, str, list[_MayBe]]]:
        kept = await self.kept_near()
        near: dict[str, list[str]] = {}
        for row in sorted(
            (one for one in kept if one.near and one.likeness >= tuning.GROUP_ASK),
            key=lambda one: (one.likeness, one.person_id),
            reverse=True,
        ):
            near.setdefault(row.pile_id, []).append(row.person_id)
        measured = {(one.pile_id, one.person_id): one.likeness for one in kept}

        def likeness(pile_id: str, person_id: str) -> float | None:
            return measured.get((pile_id, person_id))

        proposed = await self.proposals_for(viewer, await self._store.proposed_piles())
        asked = sorted(set(near) | set(proposed))
        unnamed = await self._store.unnamed_of(asked)
        refused = await self._store.refusals_by_pile(
            asked, viewer.id, reveal=self._reveals_existence(viewer)
        )
        nothing = Refusals()

        def answered_no(pile_id: str, person_id: str) -> bool:
            faces = unnamed.get(pile_id, 0)
            refusals = refused.get((pile_id, person_id), nothing).all
            if faces == 0:
                return True
            return not answering and refusals > faces * tuning.GROUP_REFUSED_SHARE

        starters_only = frozenset(one.person_id for one in kept if one.starters)
        reason_of = await self._likeness_reasons(near, starters_only)
        found = _gathered(near, proposed, likeness, answered_no, reason_of)
        if only is not None:
            found = {only: found[only]} if only in found else {}
        names = await self._names_for(viewer, list(found))
        seen = await self._repository.waiting_faces_of(
            viewer, [pile_id for groups in found.values() for pile_id in groups]
        )

        def still_asked(pile_id: str, person_id: str) -> int:
            return seen.get(pile_id, 0) - refused.get((pile_id, person_id), nothing).seen

        return _cards_of(found, names, still_asked)

    async def kept_near(self) -> list[Near]:
        configured = await self.configuration()
        state = await self._store.near_state()
        if state.kept != state.moved or state.recognizer != configured.recognizer:
            usable = state.kept is not None and state.recognizer == configured.recognizer
            if usable and self._near_cost > tuning.NEAR_INLINE_SECONDS:
                self._refresh_near_behind()
            else:
                await self.refresh_near()
        return await self._store.near_rows()

    def _refresh_near_behind(self) -> None:
        running = self._near_refresh
        if running is not None and not running.done():
            return
        self._near_refresh = asyncio.ensure_future(self._refreshed_behind())
        self._near_refresh.add_done_callback(_logged)

    async def _refreshed_behind(self) -> bool:
        return await self.refresh_near(tell=True)

    async def refresh_near(self, *, tell: bool = False) -> bool:
        async with self._near_lock:
            configured = await self.configuration()
            state = await self._store.near_state()
            if state.kept == state.moved and state.recognizer == configured.recognizer:
                return False
            started = time.perf_counter()
            rows = await self.near_worked_out()
            await self._store.keep_near(
                rows, at=state.moved, recognizer=configured.recognizer, tell=tell
            )
            self._near_cost = time.perf_counter() - started
            return True

    async def near_worked_out(self) -> list[Near]:
        configured = await self.configuration()
        gallery = await self._gallery_for(configured.groups, configured.recognizer)
        middles = (
            await self._store.open_pile_middles(
                configured.recognizer, at_least=tuning.GROUP_AT_LEAST
            )
            if len(gallery)
            else []
        )
        people, grid = await in_turn(
            _closeness, gallery, [middle for _pile_id, middle, _unnamed in middles]
        )
        row_of = {pile_id: row for row, (pile_id, _middle, _unnamed) in enumerate(middles)}
        column_of = {person_id: column for column, person_id in enumerate(people)}
        pairs = {
            (pile_id, person_id)
            for pile_id, persons in _near_people(people, grid, row_of).items()
            for person_id in persons
        }
        near = set(pairs)
        for one in await self._store.pile_proposals(await self._store.proposed_piles()):
            if one.pile_id in row_of and one.person_id in column_of:
                pairs.add((one.pile_id, one.person_id))
        return [
            Near(
                pile_id=pile_id,
                person_id=person_id,
                likeness=float(grid[row_of[pile_id]][column_of[person_id]]),
                near=(pile_id, person_id) in near,
                starters=person_id in gallery.starters_only,
            )
            for pile_id, person_id in sorted(pairs)
        ]

    async def _likeness_reasons(
        self, near: Mapping[str, Sequence[str]], starters_only: frozenset[str]
    ) -> dict[str, GroupReason]:
        everyone = {person_id for candidates in near.values() for person_id in candidates}
        boxes = await self._store.starter_boxes(sorted(everyone & starters_only))
        return {
            person_id: GroupReason(kind=STARTER_REASON, box_names=boxes.get(person_id, ()))
            if person_id in starters_only
            else GroupReason(kind=LIKENESS_REASON)
            for person_id in everyone
        }

    async def _groups_standing(self, viewer: Viewer, person_id: str) -> dict[str, _MayBe]:
        cards = await self._may_be_cards(viewer, only=person_id, answering=True)
        groups = [one for _id, _name, held in cards for one in held]
        whole = await self._store.faces_asked([(one.pile_id, person_id) for one in groups])
        shown = await self._shown_of(
            viewer, [track.asset_id for tracks in whole.values() for track in tracks]
        )
        for one in groups:
            one.faces = [
                track for track in whole[(one.pile_id, person_id)] if track.asset_id in shown
            ]
        return {one.pile_id: one for one in groups}

    async def confirm_groups(
        self, viewer: Viewer, person_id: str, pile_ids: Sequence[str], track_ids: Sequence[str]
    ) -> RunAnswered:
        await self._require_enabled()
        if not await self.may_see_person(viewer, person_id):
            return RunAnswered(changed=0)
        standing = await self._groups_standing(viewer, person_id)
        chosen = [pile_id for pile_id in dict.fromkeys(pile_ids) if pile_id in standing]
        in_groups = {track.id for pile_id in chosen for track in standing[pile_id].faces}
        seen = [track_id for track_id in dict.fromkeys(track_ids) if track_id in in_groups]
        actionable = await self.touchable_faces(viewer, seen)
        naming = list(actionable.allowed)
        if not naming:
            return RunAnswered(changed=0)
        return await self._name_groups_recorded(
            viewer,
            person_id,
            naming,
            sorted({pile_id for pile_id in chosen if standing[pile_id].faces}),
            groups=len(chosen),
            proposals=chosen,
        )

    async def name_groups(
        self, viewer: Viewer, track_ids: Sequence[str], person_id: str, *, made: bool = False
    ) -> RunAnswered:
        await self._require_enabled()
        piles = sorted(
            {
                track.pile_id
                for track in (await self._store.tracks(track_ids)).values()
                if track.pile_id is not None
            }
        )
        if not piles:
            named, others = await self.name_with_their_group(track_ids, person_id)
            return RunAnswered(changed=named + others)
        return await self._name_groups_recorded(
            viewer, person_id, list(track_ids), piles, groups=len(piles), made=made
        )

    async def _name_groups_recorded(
        self,
        viewer: Viewer,
        person_id: str,
        naming: Sequence[str],
        piles: Sequence[str],
        *,
        groups: int,
        proposals: Sequence[str] = (),
        made: bool = False,
    ) -> RunAnswered:
        before = await self._store.tracks_in_piles(list(piles))
        every = [track.id for tracks in before.values() for track in tracks]
        pictures = await self._store.reference_count(person_id)
        taught = Taught()
        named, _others = await self.name_with_their_group(naming, person_id, taught=taught)
        if not named:
            return RunAnswered(changed=0)
        after = await self._store.tracks([*naming, *every])
        naming_set = set(naming)
        confirmed = [
            track_id
            for track_id in naming
            if (now := after.get(track_id)) is not None
            and now.person_id == person_id
            and now.attribution is Attribution.CONFIRMED
        ]
        matched = [
            track_id
            for track_id in every
            if track_id not in naming_set
            and (now := after.get(track_id)) is not None
            and now.person_id == person_id
            and now.attribution is Attribution.MATCHED
        ]
        accepted = [
            pile_id
            for pile_id in (proposals if confirmed else ())
            if await self._store.settle_pile_proposal(pile_id, person_id, state="accepted")
        ]
        receipt = await self._record_named_groups(
            viewer,
            person_id,
            confirmed=confirmed,
            matched=matched,
            groups=groups,
            pictures=await self._store.reference_count(person_id) - pictures,
            assets=[after[track_id].asset_id for track_id in [*confirmed, *matched]],
            taught=taught,
            accepted=accepted,
            made=made,
        )
        log.info(
            "faces.groups_named",
            person_id=person_id,
            groups=groups,
            confirmed=len(confirmed),
            matched=len(matched),
        )
        return RunAnswered(changed=len(confirmed) + len(matched), decision_id=receipt)

    async def refuse_groups(
        self, viewer: Viewer, person_id: str, pile_ids: Sequence[str]
    ) -> RunAnswered:
        await self._require_enabled()
        if not await self.may_see_person(viewer, person_id):
            return RunAnswered(changed=0)
        standing = await self._groups_standing(viewer, person_id)
        chosen = [pile_id for pile_id in dict.fromkeys(pile_ids) if pile_id in standing]
        faces = [track for pile_id in chosen for track in standing[pile_id].faces]
        actionable = await self.touchable_faces(viewer, [track.id for track in faces])
        allowed = set(actionable.allowed)
        refusing = [track for track in faces if track.id in allowed]
        taken = Taken()
        for track in refusing:
            await self.reject(track.id, person_id, taken=taken)
        if not refusing:
            return RunAnswered(changed=0)
        for pile_id in chosen:
            await self._store.settle_pile_proposal(pile_id, person_id, state="refused")
        receipt = await self._record_refused_groups(
            viewer, person_id, refusing, groups=len(chosen), taken=taken
        )
        log.info(
            "faces.groups_refused", person_id=person_id, groups=len(chosen), refused=len(refusing)
        )
        return RunAnswered(changed=len(refusing), decision_id=receipt)

    async def unname_groups(
        self,
        person_id: str,
        confirmed: Sequence[str],
        offered: Sequence[str] = (),
        *,
        matched: Sequence[str] = (),
        made: Mapping[str, Sequence[str]] | None = None,
    ) -> int:
        await self._require_enabled()
        was = {
            **dict.fromkeys(offered, Attribution.SUGGESTED),
            **dict.fromkeys(matched, Attribution.MATCHED),
            **dict.fromkeys(confirmed, Attribution.CONFIRMED),
        }
        rulings = [
            Ruling(
                track_id=track_id,
                was_person=person_id,
                was=state,
                person_id=None,
                attribution=None,
                confidence=None,
            )
            for track_id, state in was.items()
        ]
        found = await self._store.tracks([ruling.track_id for ruling in rulings])
        landed = await self._store.restate(rulings)
        for track_id in confirmed:
            if track_id in landed:
                await self._store.forget_confirmation(track_id, person_id)
                await self._take_references_back(person_id, track_id, made)
        await self._settle_all(sorted({found[one].asset_id for one in landed if one in found}))
        if landed:
            await self.regroup(full=False)
        log.info("faces.groups_unnamed", person_id=person_id, faces=len(landed))
        return len(landed)

    async def unrefuse_groups(
        self, person_id: str, track_ids: Sequence[str], *, reopen: bool = True
    ) -> int:
        await self._require_enabled()
        found = await self._store.tracks(list(dict.fromkeys(track_ids)))
        back: list[str] = []
        piles: set[str] = set()
        for track_id in dict.fromkeys(track_ids):
            track = found.get(track_id)
            if track is None or track.person_id is not None:
                continue
            await self._store.forget_rejection(track_id, person_id)
            back.append(track.asset_id)
            if reopen and track.pile_id is not None:
                piles.add(track.pile_id)
        for pile_id in sorted(piles):
            await self._store.settle_pile_proposal(pile_id, person_id, state="pending")
        await self._settle_all(sorted(set(back)))
        log.info("faces.groups_unrefused", person_id=person_id, faces=len(back))
        return len(back)

    async def _record_named_groups(
        self,
        viewer: Viewer,
        person_id: str,
        *,
        confirmed: Sequence[str],
        matched: Sequence[str],
        groups: int,
        pictures: int,
        assets: Sequence[str],
        taught: Taught | None = None,
        accepted: Sequence[str] = (),
        made: bool = False,
    ) -> str:
        if self._recorder is None or not confirmed:
            return ""
        name = await self.name_of(viewer, person_id)
        if name is None:  # pragma: no cover
            return ""
        grouped = "1 group" if groups == 1 else f"{groups} groups"
        answered = await self._faces_answered(confirmed, person_id, FACE_SAID_YES)
        learned = await self._taught_payload(person_id, taught, set(confirmed))
        others = ""
        if matched:
            one = len(matched) == 1
            others = (
                f" The other {'face' if one else counted_faces(len(matched))} in the "
                f"{'group' if groups == 1 else 'groups'} {'is' if one else 'are'} named too, "
                "as Recognized by Sift."
            )
        subjects: list[Subject] = [Subject(kind="person", id=person_id)]
        subjects += [Subject(kind="asset", id=asset_id) for asset_id in dict.fromkeys(assets)]
        async with self._store.database.write() as connection:
            announce(EVERY_ADMIN, About.LIBRARY)
            return await self._recorder.record_on(
                connection,
                queue=IDENTIFIED_QUEUE,
                user_id=viewer.id,
                title=f"You said {grouped} {'is' if groups == 1 else 'are'} {name}",
                detail=(
                    f"{counted_faces(len(confirmed))} "
                    f"{'is' if len(confirmed) == 1 else 'are'} now Confirmed, and Sift "
                    f"learned from {counted_faces(pictures)}.{others} Undo clears "
                    "the name from every face and removes the pictures. No files are changed "
                    "or deleted."
                ),
                payload=json.dumps(
                    {
                        "act": NAMED_GROUPS,
                        "person_id": person_id,
                        "track_ids": list(confirmed),
                        "matched": list(matched),
                        RECEIPT_FACES: answered,
                        **learned,
                        **({"proposals": list(accepted)} if accepted else {}),
                        **({MADE_FOR_THIS: True} if made else {}),
                    }
                ),
                subjects=subjects,
            )

    async def _record_refused_groups(
        self,
        viewer: Viewer,
        person_id: str,
        refusing: Sequence[StoredTrack],
        *,
        groups: int,
        taken: Taken,
    ) -> str:
        if self._recorder is None:
            return ""
        name = await self.name_of(viewer, person_id)
        if name is None:  # pragma: no cover
            return ""
        grouped = "1 group" if groups == 1 else f"{groups} groups"
        return await self._record_no(
            viewer,
            person_id,
            title=f"You said {grouped} {'is' if groups == 1 else 'are'} not {name}",
            detail=(
                f"Sift won't suggest the {counted_faces(len(refusing))} in the "
                f"{'group' if groups == 1 else 'groups'} as {name} again. Undo lets "
                "Sift ask again. No files are changed or deleted."
            ),
            assets=[track.asset_id for track in refusing],
            payload={
                "act": REFUSED_GROUPS,
                "track_ids": [track.id for track in refusing],
                RECEIPT_FACES: [
                    _face_answered(person_id, track.asset_id, FACE_SAID_NO) for track in refusing
                ],
            },
            taken=taken,
        )

    async def proposals_for(
        self, viewer: Viewer, pile_ids: Sequence[str]
    ) -> dict[str, list[GroupProposalView]]:
        if not pile_ids or not await self.enabled():
            return {}
        stored = await self._store.pile_proposals(pile_ids)
        if not stored:
            return {}
        people = await self._repository.visible_people(
            viewer, sorted({one.person_id for one in stored})
        )
        folders = await self._repository.visible_folders_of(
            viewer, sorted({one.folder_id for one in stored})
        )
        files_of = await self._store.unnamed_files_of_piles([one.pile_id for one in stored])
        shown_of = set(
            await self._shown_of(viewer, sorted({one for got in files_of.values() for one in got}))
        )
        under = {
            folder_id: set(files)
            for folder_id, files in (
                await TreeReads(self._store.database).assets_under_many(
                    sorted({one.folder_id for one in stored if one.folder_id in folders})
                )
            ).items()
        }
        found: dict[str, list[GroupProposalView]] = {}
        for one in stored:
            person = people.get(one.person_id)
            folder = folders.get(one.folder_id)
            if person is None or folder is None:
                continue
            shown = shown_of.intersection(files_of.get(one.pile_id, ()))
            in_folder = len(shown & under[one.folder_id])
            if not in_folder:
                continue
            found.setdefault(one.pile_id, []).append(
                GroupProposalView(
                    person_id=one.person_id,
                    person_name=person.name,
                    reason=one.reason,
                    folder_id=one.folder_id,
                    folder_name=folder.name,
                    in_folder=in_folder,
                    group_files=len(shown),
                )
            )
        return found


def _near_people(
    people: Sequence[str], grid: list[list[float]], row_of: Mapping[str, int]
) -> dict[str, list[str]]:
    near: dict[str, list[str]] = {}
    for pile_id, row in row_of.items():
        over = [
            (float(grid[row][column]), person_id)
            for column, person_id in enumerate(people)
            if grid[row][column] >= tuning.GROUP_ASK
        ]
        if over:
            near[pile_id] = [person_id for _score, person_id in sorted(over, reverse=True)]
    return near


def _gathered(
    near: Mapping[str, list[str]],
    proposed: Mapping[str, list[GroupProposalView]],
    likeness: Callable[[str, str], float | None],
    answered_no: Callable[[str, str], bool],
    reason_of: Mapping[str, GroupReason],
) -> dict[str, dict[str, _MayBe]]:
    found: dict[str, dict[str, _MayBe]] = {}
    for pile_id, candidates in near.items():
        for person_id in candidates:
            if answered_no(pile_id, person_id):
                continue
            found.setdefault(person_id, {})[pile_id] = _MayBe(
                pile_id=pile_id,
                likeness=likeness(pile_id, person_id),
                reasons=[reason_of[person_id]],
                faces=[],
            )
            break
    for pile_id, proposals in proposed.items():
        for one in proposals:
            if answered_no(pile_id, one.person_id):
                continue
            entry = found.setdefault(one.person_id, {}).setdefault(
                pile_id,
                _MayBe(
                    pile_id=pile_id,
                    likeness=likeness(pile_id, one.person_id),
                    reasons=[],
                    faces=[],
                ),
            )
            entry.reasons.append(
                GroupReason(
                    kind=one.reason,
                    folder_id=one.folder_id,
                    folder_name=one.folder_name,
                    in_folder=one.in_folder,
                    group_files=one.group_files,
                )
            )
    return found


def _cards_of(
    found: Mapping[str, dict[str, _MayBe]],
    names: Mapping[str, str | None],
    still_asked: Callable[[str, str], int],
) -> list[tuple[str, str, list[_MayBe]]]:
    cards: list[tuple[str, str, list[_MayBe]]] = []
    for person_id, groups in found.items():
        name = names.get(person_id)
        if name is None:
            continue
        kept: list[_MayBe] = []
        for entry in groups.values():
            entry.size = still_asked(entry.pile_id, person_id)
            if entry.size > 0:
                kept.append(entry)
        if kept:
            kept.sort(key=_closest_first)
            cards.append((person_id, name, kept))
    cards.sort(key=lambda card: (_closest_first(card[2][0]), card[1].casefold(), card[0]))
    return cards


def _logged(done: asyncio.Future[bool]) -> None:
    if not done.cancelled() and done.exception() is not None:
        log.warning("faces.near_refresh_failed", error=repr(done.exception()))
