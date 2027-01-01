# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from sift.kernel.access import (
    Made,
    Viewer,
    by_sift,
    by_user,
    gone_from_hidden,
    people_named,
    people_named_on,
    remove_alias_on,
)
from sift.kernel.access.made_person import let_go_of_made_on
from sift.kernel.access.worded import kept_as
from sift.kernel.changes import About, announce, who_may_see_this_thing
from sift.kernel.db import Connection, Row
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.kernel.vocabulary import VIA_FACIAL_FINGERPRINTS, Subject
from sift.kernel.workbench import DOER, Named, Preview, Recorded, Reversal, Worded
from sift.slices.faces import matching, tuning
from sift.slices.faces import settings as face_settings
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.receipts import FINGERPRINTS_QUEUE
from sift.slices.faces.service_matching import MatchingMixin
from sift.slices.faces.service_references import EntryTaken, ReferencesMixin
from sift.slices.faces.store_records import Ruling, StoredTrack

log = get_logger(__name__)

_HERS = frozenset({Attribution.MATCHED.value, Attribution.CONFIRMED.value})
_NAMED = frozenset({Attribution.MATCHED, Attribution.CONFIRMED})
_ATTRIBUTIONS = frozenset(one.value for one in Attribution)

_BLOCK = 8192

MADE = "made"
CLAIMED = "claimed"
JOINED = "joined"


class NameTaken(Exception):
    def __init__(self, name: str, people: Collection[str]) -> None:
        super().__init__(name)
        self.name = name
        self.people = frozenset(people)


Face = tuple[str, str, str | None, str | None, str | None, bytes]


@dataclass(frozen=True, slots=True)
class Held:
    entries: tuple[str, ...]
    vectors: np.ndarray
    bars: np.ndarray

    def __len__(self) -> int:
        return len(self.entries)


@dataclass(frozen=True, slots=True)
class Placement:
    entry_id: str
    faces: int
    person_id: str | None
    pile_id: str | None
    unnamed: tuple[tuple[str, str, float], ...] = field(default=(), compare=False)


@dataclass(frozen=True, slots=True)
class FingerprintOffer:
    entry_id: str
    name: str
    pile_id: str
    likeness: float
    faces: int = 0
    confirmed: int | None = None
    source: str = ""


@dataclass
class FingerprintsRun:
    made: list[str] = field(default_factory=list)
    claimed: list[str] = field(default_factory=list)
    asked: int = 0


def held_from(rows: Sequence[tuple[str, bytes]], *, bar: float) -> Held:
    grouped: dict[str, list[bytes]] = {}
    for entry_id, raw in rows:
        grouped.setdefault(entry_id, []).append(raw)
    if not grouped:
        return Held(entries=(), vectors=np.zeros((0, 0), dtype=np.float32), bars=np.zeros(0))
    entries = tuple(sorted(grouped))
    middles = []
    for entry_id in entries:
        stacked = np.frombuffer(b"".join(grouped[entry_id]), dtype="<f4").reshape(
            len(grouped[entry_id]), -1
        )
        middle = stacked.mean(axis=0)
        length = float(np.linalg.norm(middle))
        middles.append(middle / length if length > 0 else middle)
    vectors = np.asarray(middles, dtype=np.float32)
    alike = matching.look_alikes(matching.alike_pairs(entries, vectors))
    bars = np.asarray(
        [
            bar
            if entry_id in alike or len(grouped[entry_id]) < tuning.STRONG_REFERENCES
            else min(bar, tuning.ENTRY_STRONG_CONFIDENCE)
            for entry_id in entries
        ],
        dtype=np.float32,
    )
    return Held(entries=entries, vectors=vectors, bars=bars)


def place(held: Held, faces: Sequence[Face], *, left_out: Collection[str] = ()) -> list[Placement]:
    if len(held) == 0 or not faces:
        return []
    width = held.vectors.shape[1]
    hers: dict[str, Counter[str]] = {}
    unnamed: dict[str, Counter[str | None]] = {}
    nobodys: dict[str, list[tuple[str, str, float]]] = {}
    counted: Counter[str] = Counter()
    skip = set(left_out)
    for start in range(0, len(faces), _BLOCK):
        block = [one for one in faces[start : start + _BLOCK] if one[0] not in skip]
        if not block:
            continue
        stacked = np.frombuffer(b"".join(one[5] for one in block), dtype="<f4")
        if stacked.size != len(block) * width:
            continue
        scores = stacked.reshape(len(block), width) @ held.vectors.T
        best = scores.argmax(axis=1)
        sure = scores[np.arange(len(block)), best]
        for index in np.flatnonzero(sure >= held.bars[best]):
            track_id, asset_id, person_id, attribution, pile_id, _ = block[int(index)]
            entry_id = held.entries[int(best[int(index)])]
            counted[entry_id] += 1
            if person_id is not None and attribution in _HERS:
                hers.setdefault(entry_id, Counter())[person_id] += 1
            else:
                unnamed.setdefault(entry_id, Counter())[pile_id] += 1
                nobodys.setdefault(entry_id, []).append(
                    (track_id, asset_id, float(sure[int(index)]))
                )
    placements: list[Placement] = []
    for entry_id in sorted(counted):
        people = hers.get(entry_id)
        person_id = min(people, key=lambda one: (-people[one], one)) if people else None
        piles = Counter(
            {pile: n for pile, n in (unnamed.get(entry_id) or Counter()).items() if pile}
        )
        pile_id = min(piles, key=lambda one: (-piles[one], one or "")) if piles else None
        placements.append(
            Placement(
                entry_id=entry_id,
                faces=counted[entry_id],
                person_id=person_id,
                pile_id=pile_id,
                unnamed=tuple(nobodys.get(entry_id, ())),
            )
        )
    return placements


class FingerprintsMixin(ReferencesMixin, MatchingMixin):
    _held_fingerprints: tuple[tuple[int, int, int], str, Held] | None = None

    async def _held(self, recognizer: str) -> Held:
        stamp = await self._store.fingerprints_stamp()
        kept = self._held_fingerprints
        if kept is not None and kept[0] == stamp and kept[1] == recognizer:
            return kept[2]
        rows = await self._store.fingerprints_held(recognizer)
        held = await in_turn(held_from, rows, bar=tuning.AUTO_APPLY_CONFIDENCE)
        self._held_fingerprints = (stamp, recognizer, held)
        return held

    async def fingerprints_match_file(self, asset_id: str) -> bool:
        if not await self.enabled():
            return False
        configured = await self.configuration()
        held = await self._held(configured.recognizer)
        if len(held) == 0:
            return False
        faces = await self._store.library_faces(configured.recognizer, asset_id)
        return bool(await in_turn(place, held, faces))

    async def _placements(self, recognizer: str) -> list[Placement]:
        held = await self._held(recognizer)
        if len(held) == 0:
            return []
        faces = await self._store.library_faces(recognizer)
        left_out = await self._store.ignored_track_ids()
        return await in_turn(place, held, faces, left_out=left_out)

    async def recognize_from_fingerprints(self) -> FingerprintsRun:
        run = FingerprintsRun()
        if not await self.enabled():
            return run
        configured = await self.configuration()
        create = bool(await self._preferences.get_app(face_settings.PEOPLE_FROM_FILES_KEY))
        refused: Mapping[str, set[str]] | None = None
        for placement in await self._placements(configured.recognizer):
            entry = await self._store.entry(placement.entry_id)
            if entry is None or entry["claimed_person_id"] is not None or entry["declined_at"]:
                continue
            name = str(entry["name"])
            if placement.person_id is not None:
                refused = await self._store.rejections() if refused is None else refused
                faces = _not_refused(placement.unnamed, placement.person_id, refused)
                given = await self._give_entry(
                    entry, placement.person_id, act=CLAIMED, by=None, faces=faces, made=None
                )
                if given is not None:
                    run.claimed.append(name)
            elif create:
                made = await self._give_entry(
                    entry,
                    None,
                    act=MADE,
                    by=None,
                    faces=placement.unnamed,
                    made=by_sift(VIA_FACIAL_FINGERPRINTS),
                )
                if made is not None:
                    run.made.append(name)
            else:
                run.asked += 1
        log.info(
            "faces.fingerprints.placed",
            made=len(run.made),
            claimed=len(run.claimed),
            asked=run.asked,
        )
        return run

    async def fingerprint_offers(self) -> list[FingerprintOffer]:
        if not await self.enabled():
            return []
        if await self._preferences.get_app(face_settings.PEOPLE_FROM_FILES_KEY):
            return []
        configured = await self.configuration()
        held = await self._held(configured.recognizer)
        if len(held) == 0:
            return []
        groups = await self._store.open_groups(configured.recognizer)
        if not groups:
            return []
        entries = {str(row["entry_id"]): row for row in await self._store.waiting_entries()}
        offers: list[FingerprintOffer] = []
        taken: set[str] = set()
        for entry_id, pile_id, likeness in await in_turn(_closest_groups, held, groups):
            row = entries.get(entry_id)
            if entry_id in taken or row is None:
                continue
            taken.add(entry_id)
            offers.append(
                FingerprintOffer(
                    entry_id=entry_id,
                    name=str(row["name"]),
                    pile_id=pile_id,
                    likeness=likeness,
                    faces=int(row["faces"]),
                    confirmed=None if row["confirmed"] is None else int(row["confirmed"]),
                    source=str(row["source"]),
                )
            )
        return offers

    async def make_person_from_entry(
        self,
        entry_id: str,
        *,
        by: str,
        viewer: Viewer | None = None,
        join: str | None = None,
        beside: Collection[str] | None = (),
    ) -> str | None:
        await self._require_enabled()
        entry = await self._store.entry(entry_id)
        if entry is None or entry["claimed_person_id"] is not None:
            return None
        name = str(entry["name"])
        if join is None and beside is not None:
            _refuse_a_namesake(name, await people_named(self._store.database, name, viewer), beside)
        configured = await self.configuration()
        faces: Sequence[tuple[str, str, float]] = ()
        for placement in await self._placements(configured.recognizer):
            if placement.entry_id == entry_id:
                faces = placement.unnamed
        if join is not None:
            faces = _not_refused(faces, join, await self._store.rejections())
            return await self._give_entry(entry, join, act=JOINED, by=by, faces=faces, made=None)
        return await self._give_entry(
            entry,
            None,
            act=MADE,
            by=by,
            faces=faces,
            made=by_user(by),
            beside=beside,
            viewer=viewer,
        )

    async def _give_entry(
        self,
        entry: Row,
        person_id: str | None,
        *,
        act: str,
        by: str | None,
        faces: Sequence[tuple[str, str, float]],
        made: Made | None,
        beside: Collection[str] | None = None,
        viewer: Viewer | None = None,
    ) -> str | None:
        held = await self._entry_held(entry)
        own = (
            str(entry["name"]) if person_id is None else await self._store.person_name(person_id)
        ) or ""
        words = [str(entry["name"]), *json.loads(str(entry["aliases"] or "[]"))]
        offered = [
            word
            for word in dict.fromkeys(one.strip() for one in words if str(one).strip())
            if word.casefold() != own.casefold() and await self._store.alias_owner(word) is None
        ]
        standing = await self._store.tracks([one[0] for one in faces])
        pictures: list[tuple[Path, bytes]] = []
        try:
            async with self._store.database.write() as connection:
                if person_id is None:
                    if made is None:  # pragma: no cover
                        raise ValueError("a person made here needs a maker")
                    if beside is not None:
                        name = str(entry["name"])
                        named_so = await people_named_on(connection, name, viewer)
                        _refuse_a_namesake(name, named_so, beside)
                    person_id = await self._store.create_person_on(
                        connection, str(entry["name"]), made
                    )
                references = await self._claim_entry_on(connection, held, person_id, pictures)
                aliases = [
                    word
                    for word in offered
                    if await self._store.add_alias_on(connection, person_id, word)
                ]
                named = await self._name_on(connection, person_id, faces, standing, by=by)
                filed = await self._store.reconcile_people_on(
                    connection, [str(one["file"]) for one in named]
                )
                shown = await who_may_see_this_thing(connection, "person", person_id)
                announce(shown, About.LIBRARY)
                await self._record_fingerprints_on(
                    connection,
                    entry,
                    person_id,
                    act=act,
                    by=by,
                    name=own or str(entry["name"]),
                    references=references,
                    aliases=aliases,
                    named=named,
                )
        except EntryTaken:
            return None
        await self._store.write_pictures(pictures)
        await self._settled_after_naming(filed)
        return person_id

    async def _name_on(
        self,
        connection: Connection,
        person_id: str,
        faces: Sequence[tuple[str, str, float]],
        standing: Mapping[str, StoredTrack],
        *,
        by: str | None,
    ) -> list[dict[str, object]]:
        rulings: list[Ruling] = []
        for track_id, _asset_id, likeness in faces:
            track = standing.get(track_id)
            if track is None or (track.person_id is not None and track.attribution in _NAMED):
                continue
            rulings.append(
                Ruling(
                    track_id=track_id,
                    was_person=track.person_id,
                    was=track.attribution,
                    person_id=person_id,
                    attribution=Attribution.MATCHED,
                    confidence=likeness,
                    named_by=NamedBy.SIFT if by is None else NamedBy.PERSON,
                )
            )
        landed = await self._store.restate_on(connection, rulings)
        return [
            {
                "track": ruling.track_id,
                "file": standing[ruling.track_id].asset_id,
                "was_person": ruling.was_person,
                "was": None if ruling.was is None else ruling.was.value,
                "confidence": standing[ruling.track_id].confidence,
            }
            for ruling in rulings
            if ruling.track_id in landed
        ]

    async def _settled_after_naming(self, filed: Mapping[str, tuple[list[str], list[str]]]) -> None:
        await self._settle_all(list(filed))
        for asset_id, (added, removed) in filed.items():
            if added or removed:
                await self._reindexer.touched(asset_id)

    async def _record_fingerprints_on(
        self,
        connection: Connection,
        entry: Row,
        person_id: str,
        *,
        act: str,
        by: str | None,
        name: str,
        references: Sequence[str],
        aliases: Sequence[str],
        named: Sequence[Mapping[str, object]],
    ) -> None:
        if self._recorder is None:
            return
        pack = str(entry["pack"])
        title = (
            f"Created {name} from facial fingerprints"
            if act == MADE
            else f"Added facial fingerprints of {entry['name']} to {name}"
        )
        files = dict.fromkeys(str(one["file"]) for one in named)
        await self._recorder.record_on(
            connection,
            queue=FINGERPRINTS_QUEUE,
            user_id=by,
            via=VIA_FACIAL_FINGERPRINTS,
            title=title,
            detail="",
            payload=json.dumps(
                {
                    "act": act,
                    "person_id": person_id,
                    "entry_id": str(entry["id"]),
                    "entry": str(entry["name"]),
                    "from": pack,
                    "references": list(references),
                    "aliases": list(aliases),
                    "named": [dict(one) for one in named],
                }
            ),
            subjects=[
                Subject(kind="person", id=person_id),
                *(Subject(kind="asset", id=asset_id) for asset_id in files),
            ],
        )

    async def _unname(
        self,
        person_id: str,
        named: Sequence[tuple[str, str | None, Attribution | None, float | None]],
    ) -> int:
        if not named:
            return 0
        live = await self._store.live_ids([one[0] for one in named])
        rulings = [
            Ruling(
                track_id=live.get(track_id, track_id),
                was_person=person_id,
                was=Attribution.MATCHED,
                person_id=before,
                attribution=how if before is not None else None,
                confidence=sure if before is not None else None,
            )
            for track_id, before, how, sure in named
        ]
        landed = await self._store.restate(rulings)
        found = await self._store.tracks(sorted(landed))
        files = sorted({track.asset_id for track in found.values()})
        await self._store.unlearn_recognitions(person_id, files)
        await self._settle_all(files)
        if any(one.person_id is None for one in found.values()) and await self.enabled():
            await self.regroup(full=False)
        return len(landed)

    async def undo_fingerprints(self, receipt_id: str, payload: Mapping[str, object]) -> Reversal:
        person_id = str(payload.get("person_id") or "")
        entry_id = str(payload.get("entry_id") or "")
        raw_references = payload.get("references")
        references = (
            [str(one) for one in raw_references] if isinstance(raw_references, list) else []
        )
        raw_aliases = payload.get("aliases")
        aliases = [str(one) for one in raw_aliases] if isinstance(raw_aliases, list) else []
        if not person_id or not entry_id:
            return Reversal(
                put_back=0,
                of=1,
                said="That record no longer says which facial fingerprints it added, so it can't be undone.",
            )
        named = _was_named(payload.get("named"))
        kept = await kept_as(
            self._store.database, "person", {person_id, *(one[1] for one in named if one[1])}
        )
        made = payload.get("act") == MADE and person_id not in kept
        person_id = kept.get(person_id, person_id)
        named = [
            (track, None if was is None else kept.get(was, was), how, sure)
            for track, was, how, sure in named
        ]
        if made:
            async with self._store.database.write() as connection:
                await gone_from_hidden.keep(connection, "person", person_id)
        await self._unname(person_id, named)
        taken: list[str] = []
        if await self.enabled():
            taken, _ = await self.take_back_recognitions(person_id, references, since=receipt_id)
        await self._store.remove_references_by_id(person_id, references)
        await self._store.decline_entry(entry_id)
        removed, said = False, None
        name = await self._store.person_name(person_id)
        async with self._store.database.write() as connection:
            for alias in aliases:
                await remove_alias_on(connection, person_id=person_id, alias=alias)
            announce(await who_may_see_this_thing(connection, "person", person_id), About.LIBRARY)
            if made and name is not None:
                removed, said = await let_go_of_made_on(connection, person_id, name)
        if removed and await self.enabled():
            await self.release_deleted()
        log.info("faces.fingerprints.undone", removed=removed, references=len(references))
        return Reversal(put_back=1, of=1, said=None if removed else said, along=tuple(taken))


def _refuse_a_namesake(name: str, found: Sequence[str], beside: Collection[str]) -> None:
    if set(found) - set(beside):
        raise NameTaken(name, found)


def _not_refused(
    faces: Sequence[tuple[str, str, float]], person_id: str, refused: Mapping[str, set[str]]
) -> list[tuple[str, str, float]]:
    return [one for one in faces if person_id not in refused.get(one[0], ())]


def _was_named(raw: object) -> list[tuple[str, str | None, Attribution | None, float | None]]:
    found: list[tuple[str, str | None, Attribution | None, float | None]] = []
    for one in raw if isinstance(raw, list) else ():
        if not isinstance(one, dict) or not isinstance(one.get("track"), str):
            continue
        was = one.get("was")
        before = one.get("was_person")
        sure = one.get("confidence")
        found.append(
            (
                str(one["track"]),
                before if isinstance(before, str) else None,
                Attribution(was) if was in _ATTRIBUTIONS else None,
                float(sure) if isinstance(sure, (int, float)) else None,
            )
        )
    return found


def _closest_groups(
    held: Held, groups: Sequence[tuple[str, bytes]]
) -> list[tuple[str, str, float]]:
    width = held.vectors.shape[1]
    usable = [(pile_id, raw) for pile_id, raw in groups if len(raw) == width * 4]
    if not usable:
        return []
    middles = np.frombuffer(b"".join(raw for _, raw in usable), dtype="<f4").reshape(
        len(usable), width
    )
    lengths = np.linalg.norm(middles, axis=1, keepdims=True)
    middles = middles / np.where(lengths > 0, lengths, 1.0)
    scores = middles @ held.vectors.T
    found: list[tuple[str, str, float]] = []
    for group, entry in zip(*np.nonzero(scores >= held.bars[np.newaxis, :]), strict=True):
        found.append(
            (held.entries[int(entry)], usable[int(group)][0], float(scores[int(group), int(entry)]))
        )
    found.sort(key=lambda one: (-one[2], one[0], one[1]))
    return found


class FingerprintRecords:
    name = FINGERPRINTS_QUEUE
    reversible = True

    def __init__(self, service: FingerprintsMixin) -> None:
        self._service = service

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        try:
            held = json.loads(payload)
        except ValueError:
            return False
        if not isinstance(held, dict):
            return False
        return await self._service.undo_fingerprints(receipt_id, held)

    def worded(self, recorded: Recorded) -> Worded | None:
        held = recorded.held()
        person_id, entry = held.get("person_id"), held.get("entry")
        if not isinstance(person_id, str) or not isinstance(entry, str):
            return None
        person = Named(kind="person", id=person_id, recorded=entry)
        if held.get("act") == "made":
            return Worded(said=(DOER, " created ", person, " from facial fingerprints"))
        said = (DOER, f" added the facial fingerprints of {entry} to ", person)
        if held.get("act") == JOINED:
            given = held.get("references")
            count = len(given) if isinstance(given, list) else 0
            faces = "1 face was" if count == 1 else f"{count:,} faces were"
            return Worded(said=said, more=(f"{faces} added.",))
        return Worded(
            said=said,
            more=(f"Sift went by the faces that match {entry}, never by the name.",),
        )
