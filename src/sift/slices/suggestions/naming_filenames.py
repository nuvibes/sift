# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sift.kernel.text import clean_stored_text
from sift.slices.suggestions.naming_words import (
    _BRACKETED,
    STOP_WORDS,
    Segment,
    classify,
    reads_like_a_name,
    strip_noise,
)


def _fields(filename: str) -> list[str]:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    without_ids = _BRACKETED.sub(" ", clean_stored_text(stem))
    return [part.strip() for part in without_ids.split(" - ") if part.strip()]


def repeated_prefix(filenames: Sequence[str]) -> str:
    if len(filenames) < 2:
        return ""
    prefixes = {tuple(_fields(name)[:1]) for name in filenames}
    if len(prefixes) != 1:
        return ""
    (only,) = prefixes
    if not only:
        return ""
    prefix = only[0]
    return prefix if reads_like_a_name(prefix) else ""


_ALL_ID = re.compile(
    # quirk: A regex counts an underscore as part of a word, so \b does not match before one
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])|^[0-9a-f]{16,}$",
    re.IGNORECASE,
)


_STRONG_MACHINE = re.compile(
    r"""(?ix)
    [\s._\-]*
    (?:
        [\[\(\{][^\]\)\}]*[\]\)\}]      # a bracketed id
      | \d{4}[-_.]\d{1,2}[-_.]\d{1,2}         # 2020-05-07
      | \d{1,2}[-_.]\d{1,2}[-_.]\d{2,4}       # 07-05-2020
      | \d{2}[-_.]\d{2}[-_.]\d{2}             # 21.22.22
      | \d{4,}                                 # four or more digits
      | (?=[a-z0-9]*\d)(?=[a-z0-9]*[a-z])[a-z0-9]{6,}   # a hash or an opaque id
    )
    $"""
)


_WEAK_MACHINE = re.compile(
    r"""(?ix)
    [\s._\-]*
    (?:
        \d{3,4}[pi]                            # 1080p
      | from[-_]?\d+[a-z]?                     # a clip range a downloader appended
      | \d{1,3}[a-z]?                          # a small counter, or `23s`
      | [a-z]{1,6}                              # a word, kept only if the vocabulary knows it
    )
    $"""
)


MIN_MACHINE_NAME = 3


MIN_PEELED_NAME = 4


_MAX_PEEL = 8


@dataclass(frozen=True, slots=True)
class _Peeled:
    rest: str
    evidence: bool
    inside: bool


def _peel_once(rest: str) -> _Peeled | None:
    shorter = _STRONG_MACHINE.sub("", rest, count=1)
    if shorter != rest:
        return _Peeled(shorter.strip(" ._-"), True, _cut_inside(rest, shorter))
    shorter = _WEAK_MACHINE.sub("", rest, count=1)
    if shorter == rest:
        return None
    taken = rest[len(shorter) :].strip(" ._-").casefold()
    if taken.isalpha() and taken not in STOP_WORDS:
        return None
    return _Peeled(shorter.strip(" ._-"), False, _cut_inside(rest, shorter))


def _cut_inside(rest: str, shorter: str) -> bool:
    return bool(shorter) and rest[len(shorter) :][:1] not in " ._-"


def username_in_filename(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    rest = clean_stored_text(stem).strip()
    if _ALL_ID.match(rest.strip()):
        return ""
    evidence = False
    guessed = False
    for _ in range(_MAX_PEEL):
        taken = _peel_once(rest)
        if taken is None or not taken.rest.strip(" ._-"):
            break
        rest = taken.rest
        evidence = evidence or taken.evidence
        guessed = guessed or taken.inside
    if not evidence:
        return ""
    parts = [part for part in re.split(r"[\s_]+", rest) if part]
    while parts and classify(parts[0]) is Segment.SITE:
        parts = parts[1:]
    candidate = " ".join(parts)
    if not candidate or _ALL_ID.match(candidate.replace(" ", "")):
        return ""
    if len(candidate.replace(" ", "")) < MIN_MACHINE_NAME:
        return ""
    found = strip_noise(candidate) if reads_like_a_name(candidate) else ""
    if guessed and len(found.replace(" ", "")) < MIN_PEELED_NAME:
        return ""
    return found


_USERNAME_NUMBER = re.compile(r"^\d{6,14}$")


_MEDIA_NUMBER = re.compile(r"^\d{15,}$")


def username_and_number_in_filename(filename: str) -> tuple[str, str] | None:
    username = username_in_filename(filename)
    if not username:
        return None
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    fields = [part for part in re.split(r"[\s._\-]+", clean_stored_text(stem)) if part]
    seen_post = False
    numbers: list[str] = []
    for field in fields:
        if _MEDIA_NUMBER.match(field):
            seen_post = True
            continue
        if seen_post and _USERNAME_NUMBER.match(field):
            numbers.append(field)
    if len(set(numbers)) != 1:
        return None
    return (username, numbers[0])


@dataclass(frozen=True, slots=True)
class Username:
    site: str
    name: str
    number: str


@dataclass(frozen=True, slots=True)
class Posted:
    site: str
    username: str
    number: str
    media: str
    saved: str

    @property
    def where(self) -> Username:
        return Username(site=self.site, name=self.username, number=self.number)


def one_post(posted: Posted) -> tuple[str, str]:
    return (posted.number, posted.saved)


def posts_among(readings: Iterable[tuple[str, Posted]]) -> dict[Username, dict[str, list[str]]]:
    found: dict[Username, dict[tuple[str, str], dict[str, int]]] = {}
    for asset_id, posted in readings:
        by_post = found.setdefault(posted.where, {})
        by_post.setdefault(one_post(posted), {})[asset_id] = int(posted.media)
    return {
        where: {
            post[1]: sorted(files, key=lambda one: files[one]) for post, files in by_post.items()
        }
        for where, by_post in found.items()
    }


@dataclass(frozen=True, slots=True)
class Signature:
    site: str
    shape: re.Pattern[str]
    clock: str | None = None

    @property
    def names_username(self) -> bool:
        return "username" in self.shape.groupindex


SIGNATURES: tuple[Signature, ...] = (
    Signature(
        site="Instagram",
        shape=re.compile(
            r"^(?P<username>\S.*?)_(?P<saved>\d{10})_(?P<media>\d{19})_(?P<number>\d{6,14})$"
        ),
    ),
    Signature(
        site="Instagram",
        shape=re.compile(
            r"^(?P<saved>\d{4}-\d{2}-\d{2} \d{2}\.\d{2}\.\d{2}) "
            r"(?P<media>\d{19})_(?P<number>\d{6,14})$"
        ),
        clock="%Y-%m-%d %H.%M.%S",
    ),
)


EPOCH_WINDOW = 86_400


def _saved_second(signature: Signature, spelling: str) -> str:
    if signature.clock is None:
        second = int(spelling)
    else:
        try:
            second = int(
                datetime.strptime(spelling, signature.clock).replace(tzinfo=UTC).timestamp()
            )
        except ValueError:
            return ""
    return "" if abs(second) < EPOCH_WINDOW else str(second)


def posted_in_filename(filename: str) -> Posted | None:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    cleaned = clean_stored_text(stem).strip()
    for signature in SIGNATURES:
        found = signature.shape.match(cleaned)
        if found is None:
            continue
        username = found.group("username") if signature.names_username else ""
        if signature.names_username and not reads_like_a_name(username):
            return None
        return Posted(
            site=signature.site,
            username=username,
            number=found.group("number"),
            media=found.group("media"),
            saved=_saved_second(signature, found.group("saved")),
        )
    return None


_USERNAME_FOLDER = re.compile(r"^\s*(?P<username>[^()]+?)\s*\((?P<site>[^()]+)\)\s*$")


def mirror_in_folder(name: str, *, sites: Iterable[str] = ()) -> tuple[str, str] | None:
    found = _USERNAME_FOLDER.match(clean_stored_text(name))
    if found is None:
        return None
    username, site = found.group("username"), found.group("site")
    if classify(site, sites=sites) is not Segment.SITE:
        return None
    return (username, site) if reads_like_a_name(username) else None


def person_in_filename(filename: str, *, after_prefix: bool) -> str:
    fields = _fields(filename)
    wanted = 1 if after_prefix else 0
    machine = username_in_filename(filename)
    if len(fields) <= wanted or (len(fields) < wanted + 2 and not after_prefix):
        return machine
    candidate = fields[wanted]
    found = strip_noise(candidate) if reads_like_a_name(candidate) else ""
    return found or machine
