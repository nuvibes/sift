# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from sift.kernel.text import clean_stored_text
from sift.slices.suggestions.naming_filenames import (
    Posted,
    Username,
    mirror_in_folder,
    one_post,
    person_in_filename,
    posted_in_filename,
    posts_among,
    repeated_prefix,
    username_and_number_in_filename,
    username_in_filename,
)
from sift.slices.suggestions.naming_known import (
    NEAR_MISS_EDITS,
    KnownName,
    fold_known,
    known_names_in,
    known_people_in,
    near_misses,
)
from sift.slices.suggestions.naming_words import (
    PARSER_VERSION,
    STOP_WORDS,
    Reading,
    Segment,
    classify,
    fold,
    is_date_like,
    is_stop_folder,
    never_a_person,
    reads_like_a_name,
    strip_noise,
)

_KNOWN_COVERAGE = 0.5


def people_in(name: str, *, known: Sequence[KnownName] = ()) -> list[str]:
    stripped = strip_noise(name)
    recognised = known_people_in(name, known)
    covered = sum(len(fold(found)) for _, found in recognised)
    if recognised and covered >= len(stripped) * _KNOWN_COVERAGE:
        return [found for _, found in recognised]
    written = clean_stored_text(name)
    parts = [
        strip_noise(part)
        for part in re.split(r"\s(?:and|&|\+)\s|&|\+", written, flags=re.IGNORECASE)
    ]
    halves = [part for part in parts if part and reads_like_a_name(part)]
    if len(halves) > 1 and any(known_people_in(half, known) for half in halves):
        return [half for half in halves if not never_a_person(half)]
    return [stripped] if stripped and reads_like_a_name(stripped) else []


def _deepest_name(chain: Sequence[str], kinds: Sequence[Segment]) -> int | None:
    name_at: int | None = None
    skipped_one = False
    for index in range(len(chain) - 1, -1, -1):
        if kinds[index] is not Segment.WORD:
            continue
        if reads_like_a_name(chain[index]):
            name_at = index
            break
        if skipped_one:
            break
        skipped_one = True
    return name_at


def _known_above(
    chain: Sequence[str], kinds: Sequence[Segment], name_at: int, known: Sequence[KnownName]
) -> int:
    by_name = {one.folded for one in known}
    if fold(strip_noise(chain[name_at])) not in by_name:
        for index in range(name_at - 1, -1, -1):
            if kinds[index] is not Segment.WORD:
                continue
            folded = fold(strip_noise(chain[index]))
            if folded and folded in by_name:
                name_at = index
                break
    return name_at


def read_chain(
    chain: Sequence[str],
    *,
    sites: Iterable[str] = (),
    known: Sequence[KnownName] = (),
) -> Reading:
    kinds = [classify(part, sites=sites) for part in chain]

    name_at = _deepest_name(chain, kinds)

    if name_at is not None and known:
        name_at = _known_above(chain, kinds, name_at, known)

    site_at: int | None = None
    for index in range(len(chain) - 1, -1, -1):
        if kinds[index] is Segment.SITE:
            site_at = index
            break

    if name_at is None:
        site = clean_stored_text(chain[site_at]).strip() if site_at is not None else ""
        return Reading(site=site)

    name = strip_noise(chain[name_at])

    site = ""
    is_username = False
    if site_at is not None:
        site = clean_stored_text(chain[site_at]).strip()
        is_username = site_at < name_at and all(
            kind is Segment.JUNK for kind in kinds[site_at + 1 : name_at]
        )

    return Reading(name=name, site=site, is_username=is_username, depth=name_at)


__all__ = [
    "NEAR_MISS_EDITS",
    "PARSER_VERSION",
    "STOP_WORDS",
    "KnownName",
    "Posted",
    "Reading",
    "Segment",
    "Username",
    "classify",
    "fold",
    "fold_known",
    "is_date_like",
    "is_stop_folder",
    "known_names_in",
    "known_people_in",
    "mirror_in_folder",
    "near_misses",
    "never_a_person",
    "one_post",
    "person_in_filename",
    "posted_in_filename",
    "posts_among",
    "reads_like_a_name",
    "repeated_prefix",
    "strip_noise",
    "username_and_number_in_filename",
    "username_in_filename",
]
