# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from itertools import combinations
from typing import Protocol

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.catalog import (
    files_kept_from_swaps,
    people_named,
)
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.content.perceptual import distance
from sift.kernel.db import Database, in_clause
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.slices.swap import store
from sift.slices.swap.models import (
    Diff,
    HeldFile,
    HeldReason,
    MatchedBy,
    Offer,
    OfferedFile,
    OfferedPerson,
    OfferScreen,
    PersonRow,
    SharedFile,
)

ROWS_UP_TO = 10

LARGEST = 5

_BLOCKS = 4

_METHOD: Mapping[str, str] = {"video": "video_phash", "image": "phash"}


@dataclass(frozen=True, slots=True)
class NearRule:
    video_phash: int
    phash: int
    max_duration_gap_ms: int | None

    @classmethod
    def from_bound(cls, bound: Mapping[str, object]) -> NearRule:
        video, picture, gap = bound["video_phash"], bound["phash"], bound["gap"]
        if not isinstance(video, int) or not isinstance(picture, int):
            raise TypeError("the duplicate rule's thresholds are whole numbers of bits")
        if gap is not None and not isinstance(gap, int):
            raise TypeError("the duplicate rule's gap is milliseconds or nothing")
        return cls(video_phash=video, phash=picture, max_duration_gap_ms=gap)

    def bits(self, method: str) -> int:
        return self.video_phash if method == "video_phash" else self.phash


@dataclass(frozen=True, slots=True)
class Held:
    asset_id: str
    media_type: str
    identity: str
    video_phash: str | None = None
    phash: str | None = None
    fingerprint_version: int | None = None
    duration_ms: int | None = None
    oshash: str | None = None
    size: int | None = None

    def fingerprint(self, method: str) -> str | None:
        return self.video_phash if method == "video_phash" else self.phash


class HeldRow(Protocol):
    @property
    def asset_id(self) -> str: ...
    @property
    def identity(self) -> str: ...
    @property
    def media_type(self) -> str: ...
    @property
    def phash(self) -> str | None: ...
    @property
    def video_phash(self) -> str | None: ...
    @property
    def duration_ms(self) -> int | None: ...
    @property
    def fingerprint_version(self) -> int | None: ...
    @property
    def oshash(self) -> str | None: ...
    @property
    def size_bytes(self) -> int | None: ...


def held_from(rows: Iterable[HeldRow]) -> list[Held]:
    return [
        Held(
            asset_id=row.asset_id,
            media_type=row.media_type,
            identity=row.identity,
            video_phash=row.video_phash,
            phash=row.phash,
            fingerprint_version=row.fingerprint_version,
            duration_ms=row.duration_ms,
            oshash=row.oshash,
            size=row.size_bytes,
        )
        for row in rows
    ]


@dataclass(frozen=True, slots=True)
class Already:
    reason: HeldReason
    asset_id: str


@dataclass(frozen=True, slots=True)
class Assessment:
    wanted: tuple[str, ...]
    already: Mapping[str, Already]


class _Index:
    def __init__(self, held: Iterable[Held], method: str, bits: int) -> None:
        self._method = method
        self._bits = bits
        self._radius = max(0, bits) // _BLOCKS
        self._buckets: list[dict[int, list[Held]]] = [{} for _ in range(_BLOCKS)]
        self._lengths: set[int] = set()
        for one in held:
            blocks = _blocks(one.fingerprint(method))
            if blocks is None or one.fingerprint_version is None:
                continue
            self._lengths.add(len(one.fingerprint(method) or ""))
            for position, value in enumerate(blocks):
                self._buckets[position].setdefault(value, []).append(one)

    def near(self, fingerprint: str | None) -> list[Held]:
        if fingerprint is None or len(fingerprint) not in self._lengths:
            return []
        blocks = _blocks(fingerprint)
        if blocks is None or self._bits < 0:
            return []
        width = len(fingerprint) // _BLOCKS * 4
        masks = _masks(width, self._radius)
        found: dict[str, Held] = {}
        for position, value in enumerate(blocks):
            bucket = self._buckets[position]
            for mask in masks:
                for one in bucket.get(value ^ mask, ()):
                    found.setdefault(one.asset_id, one)
        return list(found.values())


def _blocks(fingerprint: str | None) -> tuple[int, ...] | None:
    if not fingerprint or len(fingerprint) % _BLOCKS:
        return None
    step = len(fingerprint) // _BLOCKS
    try:
        return tuple(
            int(fingerprint[start : start + step], 16) for start in range(0, len(fingerprint), step)
        )
    except ValueError:
        return None


@cache
def _masks(width: int, radius: int) -> tuple[int, ...]:
    out = [0]
    for count in range(1, min(radius, width) + 1):
        for bits in combinations(range(width), count):
            mask = 0
            for bit in bits:
                mask |= 1 << bit
            out.append(mask)
    return tuple(out)


def _gap_allows(offered: OfferedFile, held: Held, gap: int | None) -> bool:
    if gap is None or offered.duration_ms is None or held.duration_ms is None:
        return True
    return abs(offered.duration_ms - held.duration_ms) <= gap


def _same_bytes(offered: OfferedFile, held: Held) -> bool:
    return (
        offered.oshash is not None
        and offered.oshash == held.oshash
        and held.size is not None
        and offered.size == held.size
    )


def wanted(
    offer: Offer, held: Iterable[Held], rule: NearRule, *, exact: Mapping[str, str] | None = None
) -> Assessment:
    holdings = list(held)
    same_file = {one.identity: one.asset_id for one in holdings}
    same_file.update(exact or {})
    indexes = {
        method: _Index(
            (one for one in holdings if _METHOD.get(one.media_type) == method),
            method,
            rule.bits(method),
        )
        for method in set(_METHOD.values())
    }
    keys: list[str] = []
    already: dict[str, Already] = {}
    for offered in offer.files:
        if (here := same_file.get(offered.identity)) is not None:
            already[offered.key] = Already(reason="same", asset_id=here)
            continue
        method = _METHOD.get(offered.kind)
        fingerprint = offered.video_phash if method == "video_phash" else offered.phash
        best: tuple[bool, int, str] | None = None
        if method is not None and offered.fingerprint_version is not None:
            for one in indexes[method].near(fingerprint):
                if one.fingerprint_version != offered.fingerprint_version:
                    continue
                apart = distance(fingerprint or "", one.fingerprint(method) or "")
                if apart is None or apart > rule.bits(method):
                    continue
                if not _gap_allows(offered, one, rule.max_duration_gap_ms):
                    continue
                candidate = (not _same_bytes(offered, one), apart, one.asset_id)
                if best is None or candidate < best:
                    best = candidate
        if best is None:
            keys.append(offered.key)
        else:
            already[offered.key] = Already(reason="near" if best[0] else "same", asset_id=best[2])
    return Assessment(wanted=tuple(keys), already=already)


_LANDED_AS = "SELECT identity, asset_id FROM swap_landed_as WHERE identity IN (?*)"
_LANDED_AS_FROM = (
    "SELECT identity, asset_id FROM swap_landed_as WHERE identity IN (?*) AND device = ?"
)


async def held_exactly(
    database: Database, identities: Sequence[str], device: str | None = None
) -> dict[str, str]:
    wanted_ids = list(dict.fromkeys(identities))
    found: dict[str, str] = {}
    for start in range(0, len(wanted_ids), MAX_PAGE_SIZE):
        page = wanted_ids[start : start + MAX_PAGE_SIZE]
        if device is None:
            sql, params = in_clause(_LANDED_AS, page)
        else:
            sql, params = in_clause(_LANDED_AS_FROM, page)
            params = [*params, device]
        for row in await database.fetch_all(sql, params):
            found[str(row["identity"])] = str(row["asset_id"])
    found.update(await DuplicateReads(database).held_by_identity(wanted_ids))
    return found


@dataclass(frozen=True, slots=True)
class PersonMatch:
    person_id: str | None = None
    name: str | None = None
    by: MatchedBy | None = None


async def match_people(
    database: Database, access: Repository, viewer: Viewer, people: Sequence[OfferedPerson]
) -> dict[int, PersonMatch]:
    by_box = await store.people_by_box(database, [box for one in people for box in one.boxes])
    matches: dict[int, PersonMatch] = {}
    for index, person in enumerate(people):
        matches[index] = await _match_one(database, access, viewer, person, by_box)
    return matches


async def _match_one(
    database: Database,
    access: Repository,
    viewer: Viewer,
    person: OfferedPerson,
    by_box: Mapping[str, set[str]],
) -> PersonMatch:
    boxed = {person_id for box in person.boxes for person_id in by_box.get(box, set())}
    decided = await _decide(access, viewer, boxed, "box")
    if decided is not None:
        return decided
    named = set(await people_named(database, person.name, viewer))
    decided = await _decide(access, viewer, named, "name")
    if decided is not None:
        return decided
    aliased: set[str] = set()
    for alias in person.aliases:
        aliased.update(await people_named(database, alias, viewer))
    return await _decide(access, viewer, aliased, "alias") or PersonMatch()


async def _decide(
    access: Repository, viewer: Viewer, candidates: set[str], by: MatchedBy
) -> PersonMatch | None:
    if not candidates:
        return None
    visible = await access.visible_people(viewer, sorted(candidates))
    if not visible:
        return None
    if len(visible) > 1:
        return PersonMatch()
    ((person_id, seen),) = visible.items()
    return PersonMatch(person_id=person_id, name=seen.name, by=by)


def shared_files(offer: Offer, already: Container[str]) -> list[SharedFile]:
    return [
        SharedFile(key=one.key, title=one.title, people=sorted(set(one.people)))
        for one in offer.files
        if one.key not in already and len(set(one.people)) > 1
    ]


def screen(offer: Offer, assessment: Assessment, matches: Mapping[int, PersonMatch]) -> OfferScreen:
    wanted_keys = set(assessment.wanted)
    rows: list[PersonRow] = []
    per_files: list[int] = [0] * len(offer.people)
    per_bytes: list[int] = [0] * len(offer.people)
    per_held: list[int] = [0] * len(offer.people)
    total_files = total_bytes = unfiled_files = unfiled_bytes = 0
    for one in offer.files:
        people = set(one.people)
        if one.key not in wanted_keys:
            for index in people:
                per_held[index] += 1
            continue
        total_files += 1
        total_bytes += one.size
        if not people:
            unfiled_files += 1
            unfiled_bytes += one.size
        for index in people:
            per_files[index] += 1
            per_bytes[index] += one.size
    for index, person in enumerate(offer.people):
        match = matches.get(index) or PersonMatch()
        rows.append(
            PersonRow(
                index=index,
                name=person.name,
                files=per_files[index],
                bytes=per_bytes[index],
                held=per_held[index],
                faces=len(person.faces.faces) if person.faces is not None else 0,
                confirmed=person.faces.confirmed if person.faces is not None else None,
                match_id=match.person_id,
                match_name=match.name,
                matched_by=match.by,
            )
        )
    under_two = shared_files(offer, assessment.already)
    held = [
        HeldFile(key=one.key, title=one.title, reason=assessment.already[one.key].reason)
        for one in offer.files
        if one.key in assessment.already
    ]
    whole = len(rows) > ROWS_UP_TO
    largest = sorted(rows, key=lambda row: (-row.bytes, -row.files, row.index))[:LARGEST]
    return OfferScreen(
        layout="whole" if whole else "rows",
        rows=largest if whole else rows,
        everyone=rows if whole else [],
        offered_files=len(offer.files),
        offered_bytes=sum(one.size for one in offer.files),
        files=total_files,
        bytes=total_bytes,
        shared=len(under_two),
        shared_file=under_two[0] if len(under_two) == 1 else None,
        unfiled_files=unfiled_files,
        unfiled_bytes=unfiled_bytes,
        held=held,
    )


def choose(
    offer: Offer,
    assessment: Assessment,
    *,
    skipped: Iterable[int] = (),
    unticked: Iterable[str] = (),
    ticked: Iterable[str] = (),
) -> list[str]:
    looks = {key for key, one in assessment.already.items() if one.reason == "near"}
    lacking = set(assessment.wanted) | (looks & set(ticked))
    passed = set(skipped)
    dropped = set(unticked)
    return [
        one.key
        for one in offer.files
        if one.key in lacking
        and one.key not in dropped
        and (not one.people or any(index not in passed for index in one.people))
    ]


def answer(
    offer: Offer,
    assessment: Assessment,
    matches: Mapping[int, PersonMatch],
    *,
    skipped: Iterable[int] = (),
    unticked: Iterable[str] = (),
    ticked: Iterable[str] = (),
) -> Diff:
    return Diff(
        wanted=choose(offer, assessment, skipped=skipped, unticked=unticked, ticked=ticked),
        people={
            index: (matches.get(index) or PersonMatch()).person_id
            for index in range(len(offer.people))
        },
    )


class Choices(Protocol):
    @property
    def skipped(self) -> Iterable[int]: ...
    @property
    def unticked(self) -> Iterable[str]: ...
    @property
    def ticked(self) -> Iterable[str]: ...


@dataclass(frozen=True, slots=True)
class Reply:
    make: Callable[[Choices], Diff]
    let_go: frozenset[str] = frozenset()

    def __call__(self, choices: Choices) -> Diff:
        return self.make(choices)


async def _in_hidden(access: Repository, viewer: Viewer, asset_ids: set[str]) -> set[str]:
    if not asset_ids:
        return set()
    wanted_ids = sorted(asset_ids)
    opened = await access.visible_of(replace(viewer, show_hidden=True), wanted_ids)
    return opened - await access.visible_of(replace(viewer, show_hidden=False), wanted_ids)


async def _past_hidden(
    access: Repository,
    viewer: Viewer,
    offer: Offer,
    judged: Assessment,
    held: Sequence[Held],
    rule: NearRule,
    exact: Mapping[str, str],
) -> tuple[Assessment, frozenset[str]]:
    hidden: set[str] = set()
    let_go: set[str] = set()
    while True:
        matched = {one.asset_id for one in judged.already.values()} - hidden
        newly = await _in_hidden(access, viewer, matched)
        if not newly:
            return judged, frozenset(let_go)
        hidden |= newly
        again = {key for key, one in judged.already.items() if one.asset_id in hidden}
        redone = wanted(
            offer.model_copy(update={"files": [f for f in offer.files if f.key in again]}),
            (one for one in held if one.asset_id not in hidden),
            rule,
            exact={i: a for i, a in exact.items() if a not in hidden},
        )
        let_go |= set(redone.wanted)
        already = {k: v for k, v in judged.already.items() if k not in again} | dict(redone.already)
        judged = Assessment(
            wanted=tuple(f.key for f in offer.files if f.key not in already), already=already
        )


def _staged_wanted(
    offer: Offer,
    judged: Assessment,
    let_go: frozenset[str],
    first: Mapping[str, Already],
    staged_whole: frozenset[str],
) -> tuple[Assessment, frozenset[str]]:
    if not staged_whole:
        return judged, let_go
    forced = {
        key for key, one in judged.already.items() if key in staged_whole and one.reason == "near"
    }
    kept = {key for key in let_go if key in staged_whole and first[key].reason == "near"}
    if not forced and not kept:
        return judged, let_go
    already = {key: one for key, one in judged.already.items() if key not in forced}
    return (
        Assessment(
            wanted=tuple(one.key for one in offer.files if one.key not in already), already=already
        ),
        let_go - kept,
    )


async def assess(
    database: Database,
    access: Repository,
    viewer: Viewer,
    offer: Offer,
    *,
    held: Iterable[Held],
    rule: NearRule,
    device: str | None = None,
    awaiting: int = 0,
) -> tuple[OfferScreen, Reply]:
    kept = await files_kept_from_swaps(database)
    exact = {
        identity: asset_id
        for identity, asset_id in (
            await held_exactly(database, [one.identity for one in offer.files], device)
        ).items()
        if asset_id not in kept
    }
    holdings = [one for one in held if one.asset_id not in kept]
    judged = wanted(offer, holdings, rule, exact=exact)
    first = dict(judged.already)
    staged_whole = (
        frozenset()
        if device is None
        else frozenset(
            await store.SessionStore(database).staged_whole(device, list(judged.already))
        )
    )
    judged, let_go = await _past_hidden(access, viewer, offer, judged, holdings, rule, exact)
    judged, let_go = _staged_wanted(offer, judged, let_go, first, staged_whole)
    matches = await match_people(database, access, viewer, offer.people)

    def reply(choices: Choices) -> Diff:
        return answer(
            offer,
            judged,
            matches,
            skipped=choices.skipped,
            unticked=choices.unticked,
            ticked=choices.ticked,
        )

    drawn = screen(offer, judged, matches)
    drawn.uncompared = _uncompared(offer, judged, awaiting)
    return drawn, Reply(reply, let_go)


def _uncompared(offer: Offer, judged: Assessment, awaiting: int) -> int:
    asked = set(judged.wanted)
    methods = [
        (one, method)
        for one in offer.files
        if one.key in asked and (method := _METHOD.get(one.kind)) is not None
    ]
    unread = sum(
        1
        for one, method in methods
        if (one.video_phash if method == "video_phash" else one.phash) is None
    )
    return unread + (awaiting if any(one.kind == "video" for one, _method in methods) else 0)
