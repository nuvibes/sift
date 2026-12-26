# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the guest wants of an offer, who the offered people are here, and the screen that asks.

## A file is wanted when nothing held looks like it, by the duplicate rule in force

The first comparison is the fingerprint, because it is taken from the pictures: it survives the
strip both sides make, a remux and a re-encode, where every exact hash does not. A file the guest
received in an earlier swap has different bytes from the host's original and the same fingerprint.
So an offered file is NOT wanted when the guest holds a file of the same kind whose fingerprint is
within the duplicate rule this device is set to, and whose running time is within its gap:

- **The rule is the duplicate queue's own**, read through `NearRule.from_bound`, which takes the
  very numbers the queue's statements bind (the dedup feature's `_filter_params`: `video_phash`,
  `phash` and `gap`). There is no second copy of a threshold here, so moving the Duplicates
  closeness control moves what a swap sends in the same step.
- **The gap reads exactly as the queue reads it** (`_DIALS_SHOW`): a length nobody knows, on
  either file, is not evidence the two differ, and a gap rule that is off compares no lengths.
- **Fingerprints compare only within one generation.** `fingerprint_version` travels with the
  offer; two different generations are two different numbers for one picture, so a file whose
  generation does not match anything held is wanted. Sending a duplicate costs time; skipping a new
  file would cost the file.
- **An equal identity decides "the same file" on its own**, fingerprinted or not: equal bytes
  are the same file, and a file waiting for its first read has no fingerprint yet. The offered
  identity is matched against each held file's own and against the identity a file landed by a
  swap was offered under (`swap_landed_as`), because the strip on both sides changes the bytes:
  the original offered again has another identity from the copy it landed as. The fingerprint
  still decides every other match, since a remux or a re-encode leaves no exact key in common.
  `oshash` with the size reads only a part of the file, so it confirms a fingerprint's match
  ("the same file" rather than "a copy that looks the same") and decides nothing alone.

What this does NOT cover: a GIF. A GIF's fingerprint is thirty frames judged by how many agree,
and that judgement lives in the dedup feature's matcher; until the matcher is readable from here
a GIF is wanted unless its identity is held.

The comparison is bounded the way the queue's scan is: every fingerprint is split into four
blocks, and a pair within N bits must have a block within N // 4 bits, so the held files are
indexed by block and only those sharing a near block are compared at all.

## People: a shared stash-box id first, then the name, then an alias

A match on a stash-box id is automatic because two installs linked to the same box name one entry
the same way. Otherwise the offered name, then each offered alias, is looked up by the kernel's own
matcher (`catalog.people_named`: a person's name or any alias, ignoring case). At each step exactly
one person is a match; two is a question this cannot answer, so the person arrives as somebody new
and the ordinary merge suggestions point at the likely match. Every candidate is filtered through
the scoped read of people, so a match never names somebody the viewer could not see.

## "Do not swap" shapes nothing the other side reads

A file marked "Do not swap" here (by itself or by anything it is filed under, or by "Do not
enrich") is left out of what the guest holds, so a match against it can never turn an offered
file into one the guest says it does not want. A person is matched for the landing only: the
answer SENT carries the wanted keys and no person at all (`Diff.for_the_other_side`), so the host
cannot learn which people this library holds, marked or not.

## A file held only in Hidden is asked for, and let go on landing

What is asked for tells the other side which files are here, so a match against a file only
Hidden shows would tell it what Hidden holds. The match is read as the guest reads it, with the
vault shut (`Repository.visible_of`): an offered file whose every match is a file that read does
not show is asked for like one not held, and the screen counts it as coming. When it comes it is
let go before it lands (`Reply.let_go`, read by the receiving side), so the library still holds
one copy. A file that also matches one shown is held by that one, as before.

## A copy that only looks like one here can be ticked

An offered file with the same identity as one here, or whose fingerprint match is confirmed by
its bytes, is the same file: held, and not tickable. A file whose fingerprint only comes near one
here ("near") looks like it and may not be it: the screen shows it apart, unticked, and the guest
may tick it (`Choices.ticked`). A file this device already received WHOLE from the same device in
an earlier swap, whose end came before it was added (a staged manifest, `staged_whole`), is
wanted whatever it looks like: it is the guest's already, waiting to be added. A file whose
identity is here is still held, staged or not, since it is in the library.

None of this tells the other side what Hidden holds: a match only Hidden shows is taken out before
any of it (`_past_hidden`), so a file that looks like one only Hidden holds is asked for exactly
as one with no match is, and what is sent depends on what the guest's read shows, what it ticked,
and what is staged here, never on Hidden.

## The screen (up to ten people a row each; above that, the whole offer)

`assess` is the whole of it for the session: the assessment, the matches, the screen, and the
function that turns the guest's Take / Skip / untick into the diff frame. `screen` counts what
Take would bring per person (the files not already here, and the facial fingerprints that come
with them: a person offered for those alone is a row with no files) and the totals
count each file once; a file under two offered people counts under both rows and is counted once
in `shared`. `choose` is what the answer finally wants: a file is wanted unless it was unticked or
every offered person it is under was skipped.
"""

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

#: Up to this many offered people, the screen gives each a row; above it, the whole offer in one go.
#: Ten rows fit one screen without scrolling.
ROWS_UP_TO = 10

#: How many of the largest people the whole-offer screen names above its list.
LARGEST = 5

#: How many blocks a fingerprint is split into for the search. See the module docstring.
_BLOCKS = 4

#: Which fingerprint each kind of file is compared by, and the rule's name for it.
_METHOD: Mapping[str, str] = {"video": "video_phash", "image": "phash"}


@dataclass(frozen=True, slots=True)
class NearRule:
    """How close two files' fingerprints must be, and how close their lengths, to be one file."""

    #: The most bits two whole-video fingerprints may differ by.
    video_phash: int
    #: The most bits two pictures' fingerprints may differ by.
    phash: int
    #: The widest gap in running time, in milliseconds; None compares no lengths.
    max_duration_gap_ms: int | None

    @classmethod
    def from_bound(cls, bound: Mapping[str, object]) -> NearRule:
        """The rule from the numbers the duplicate queue binds: `video_phash`, `phash`, `gap`."""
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
    """One file the guest holds, as much as the comparison needs."""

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
    """A row of the kernel's whole-library fingerprint read (`DuplicateReads.fingerprints`)."""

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
    """The guest's holdings, from the kernel's whole-library fingerprint read.

    That read and not the scoped one, because "is this already here" is a fact about the library
    rather than about a viewer: a file in the vault is held, and receiving it again would put a
    second copy beside it. Nothing it returns leaves this device: only which offered keys are
    wanted does.
    """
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
    """Why one offered file is not wanted: which held file it is, and how sure."""

    reason: HeldReason
    asset_id: str


@dataclass(frozen=True, slots=True)
class Assessment:
    """The guest's first answer to an offer: what it lacks, and what it has and why.

    Never sent. The `Diff` that is sent carries only the wanted keys; which of the
    guest's files matched is the guest's own library.
    """

    wanted: tuple[str, ...]
    already: Mapping[str, Already]


class _Index:
    """The held files of one kind, by fingerprint block, for one rule's number of bits."""

    def __init__(self, held: Iterable[Held], method: str, bits: int) -> None:
        self._method = method
        self._bits = bits
        self._radius = max(0, bits) // _BLOCKS
        self._buckets: list[dict[int, list[Held]]] = [{} for _ in range(_BLOCKS)]
        #: The lengths held here: a fingerprint of any other can match nothing, and is not tried.
        self._lengths: set[int] = set()
        for one in held:
            blocks = _blocks(one.fingerprint(method))
            if blocks is None or one.fingerprint_version is None:
                continue
            self._lengths.add(len(one.fingerprint(method) or ""))
            for position, value in enumerate(blocks):
                self._buckets[position].setdefault(value, []).append(one)

    def near(self, fingerprint: str | None) -> list[Held]:
        """Every held file that could be within the rule of this fingerprint. Complete: a file
        within the rule shares a block within `bits // 4` bits, and every such block is looked up."""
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
    """Every value of `width` bits with at most `radius` bits set, zero first."""
    out = [0]
    for count in range(1, min(radius, width) + 1):
        for bits in combinations(range(width), count):
            mask = 0
            for bit in bits:
                mask |= 1 << bit
            out.append(mask)
    return tuple(out)


def _gap_allows(offered: OfferedFile, held: Held, gap: int | None) -> bool:
    """The queue's length rule: unknown on either side, or no rule, is no objection."""
    if gap is None or offered.duration_ms is None or held.duration_ms is None:
        return True
    return abs(offered.duration_ms - held.duration_ms) <= gap


def _same_bytes(offered: OfferedFile, held: Held) -> bool:
    """Whether the `oshash` with the size agrees; an equal identity was decided before this."""
    return (
        offered.oshash is not None
        and offered.oshash == held.oshash
        and held.size is not None
        and offered.size == held.size
    )


def wanted(
    offer: Offer, held: Iterable[Held], rule: NearRule, *, exact: Mapping[str, str] | None = None
) -> Assessment:
    """Which offered files the guest lacks, and for the rest what it holds and why. `exact` is
    the file here for an identity, fingerprinted or not (`held_exactly`)."""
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


#: Which offered identities a swap landed here, and as which file: any device's, or with
#: `_FROM_DEVICE` only the rows the offering device's own swaps wrote.
_LANDED_AS = "SELECT identity, asset_id FROM swap_landed_as WHERE identity IN (?*)"
_LANDED_AS_FROM = (
    "SELECT identity, asset_id FROM swap_landed_as WHERE identity IN (?*) AND device = ?"
)


async def held_exactly(
    database: Database, identities: Sequence[str], device: str | None = None
) -> dict[str, str]:
    """The file here for each offered identity: its own, else the one a swap landed it as. With
    `device`, only what that device's own swaps landed: another device's word that an identity
    is here (true or not) never keeps a file from this one."""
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
    """Who an offered person is on this device, or nobody yet."""

    person_id: str | None = None
    name: str | None = None
    by: MatchedBy | None = None


async def match_people(
    database: Database, access: Repository, viewer: Viewer, people: Sequence[OfferedPerson]
) -> dict[int, PersonMatch]:
    """Each offered person's match here, by index. See the module docstring for the order."""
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
    """One step's answer: the one person this viewer may see among the candidates, nobody when two
    answer (the search stops, see below), or None to go on to the next step."""
    if not candidates:
        return None
    visible = await access.visible_people(viewer, sorted(candidates))
    if not visible:
        return None
    if len(visible) > 1:
        # Two people answer to it here. Not a guess this may make: a wrong link files somebody's
        # files under somebody else, so the person arrives as new and a merge settles it.
        return PersonMatch()
    ((person_id, seen),) = visible.items()
    return PersonMatch(person_id=person_id, name=seen.name, by=by)


def shared_files(offer: Offer, already: Container[str]) -> list[SharedFile]:
    """The offered files not already here that are under more than one offered person, in the
    offer's order: what the people's rows each count, and the offer counts once."""
    return [
        SharedFile(key=one.key, title=one.title, people=sorted(set(one.people)))
        for one in offer.files
        if one.key not in already and len(set(one.people)) > 1
    ]


def screen(offer: Offer, assessment: Assessment, matches: Mapping[int, PersonMatch]) -> OfferScreen:
    """What the guest's offer screen draws: a row per person up to ten, the whole offer above."""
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
    """The keys the guest finally wants, in the offer's order.

    A file is wanted when the guest lacks it, nobody unticked it, and it is under no offered person
    or under at least one who was not skipped: skipping a person leaves their files to anybody else
    offered on them who was taken. A file that only looks like one here is wanted only ticked; a
    file held as the same is never wanted, ticked or not.
    """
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
    """The diff frame: the keys wanted after the guest's choices, and who each person is here."""
    return Diff(
        wanted=choose(offer, assessment, skipped=skipped, unticked=unticked, ticked=ticked),
        people={
            index: (matches.get(index) or PersonMatch()).person_id
            for index in range(len(offer.people))
        },
    )


class Choices(Protocol):
    """What the guest chose on the offer screen: the offered people it skipped, the files it
    unticked, and the files that only look like one here it ticked. The session's own record of
    the answer has this shape."""

    @property
    def skipped(self) -> Iterable[int]: ...
    @property
    def unticked(self) -> Iterable[str]: ...
    @property
    def ticked(self) -> Iterable[str]: ...


@dataclass(frozen=True, slots=True)
class Reply:
    """The function that turns the guest's answer into the diff frame, and the offered keys it
    asks for only so the other side cannot tell they are held in Hidden: those are let go when
    they come, never landed. Never sent and never on a screen."""

    make: Callable[[Choices], Diff]
    let_go: frozenset[str] = frozenset()

    def __call__(self, choices: Choices) -> Diff:
        return self.make(choices)


async def _in_hidden(access: Repository, viewer: Viewer, asset_ids: set[str]) -> set[str]:
    """Which of these files only Hidden shows: seen with the vault open, not with it shut."""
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
    """The assessment with every match the viewer's read does not show taken out, and the keys
    that left no match at all. Each round leaves out at least one more file, so it ends."""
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
    """A file received whole before and still staged is wanted unless its identity is here: one
    that only looks like a file here is landed, and one let go only because it looks like a file
    in Hidden is landed too, since a lookalike is not the file. Read after `_past_hidden`, so it
    reads nothing Hidden alone decides: the keys it turns wanted are wanted with Hidden or without."""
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
    """The guest's reading of an offer the moment it arrives: what the offer screen draws, and the
    function that makes the diff frame from the answer. Nothing leaves this device until that
    function is called, and then only the wanted keys (see the module docstring). `device` is the
    offering device: only its own swaps' landings stand for an identity it offers, and the files
    received whole from it before and still staged here are wanted whatever they look like (see
    "A copy that only looks like one here"). `awaiting` is how many videos here have no fingerprint
    yet."""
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
    """The files whose likeness could not be read, among those asked for and the videos here."""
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
