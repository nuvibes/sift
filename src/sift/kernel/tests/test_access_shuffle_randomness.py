# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Random order is random: over many seeds every file's place is uniform, no two files keep
company more often than chance allows, and two shuffles are unrelated. Each bound is a binomial or
normal tail at a family-wise error of one in a thousand, so a seeded run that passes today passes
every time, and a change to the shuffle that leaves a pattern fails.

The places are worked out by the engine from the order's own SQL (`asset_orders._shuffle_key`), so
the statement every page reads is the one measured."""

from __future__ import annotations

import itertools
import math
import random
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from functools import cache

import numpy as np

from sift.kernel.access.repository.asset_orders import (
    SHUFFLE_MODULUS,
    _shuffle_key,
    _shuffled_row,
    shuffle_binds,
    shuffle_keys,
)

#: A library of some thousands of files, row numbers 1 to FILES, and the seeds it is shuffled by.
FILES = 3_000
SEEDS = 200
#: The family-wise chance that any bound below fails on a truly random shuffle.
ALPHA = 1e-3
#: Two files this close or closer keep company.
NEAR = 32
BINS = 8

# The module's own fragments: nothing from run time reaches these statements.
_COUNTED = "WITH RECURSIVE n(r) AS (SELECT <<FROM>> UNION ALL SELECT r + 1 FROM n WHERE r < :top)"
_PLACES = (
    _COUNTED.replace("<<FROM>>", "1")  # noqa: S608
    + " SELECT r FROM n ORDER BY "
    + _shuffle_key("r")
    + ", r"
)
_KEYS = _COUNTED.replace("<<FROM>>", "0") + " SELECT r, " + _shuffle_key("r") + " FROM n"  # noqa: S608
_ROWS_AT = _COUNTED.replace("<<FROM>>", "0") + " SELECT r, " + _shuffled_row("r") + " FROM n"  # noqa: S608


def _places(connection: sqlite3.Connection, seed: int, files: int = 0) -> list[int]:
    """Each row number's place, from zero, in the shuffle of `seed` over `files` (`FILES`)."""
    files = files or FILES
    bound = {**shuffle_binds(seed, files), "top": files}
    rows = connection.execute(_PLACES, bound)  # nosemgrep: sift-no-string-built-sql
    places = [0] * (files + 1)
    for place, (row,) in enumerate(rows):
        places[row] = place
    return places[1:]


@cache
def _shuffles(first: int, count: int, spread: bool) -> tuple[tuple[int, ...], ...]:
    """The places under `count` seeds: consecutive from `first`, or drawn from every seed."""
    picked = random.Random(first)
    seeds = [picked.randrange(SHUFFLE_MODULUS) if spread else first + n for n in range(count)]
    with sqlite3.connect(":memory:") as connection:
        return tuple(tuple(_places(connection, seed)) for seed in seeds)


def _chance_of(trials: int, p: float, j: int) -> float:
    """The binomial chance of exactly `j` of `trials`, through logarithms so no term overflows."""
    ways = math.lgamma(trials + 1) - math.lgamma(j + 1) - math.lgamma(trials - j + 1)
    return math.exp(ways + j * math.log(p) + (trials - j) * math.log1p(-p))


def _upper_tail(trials: int, p: float, k: int) -> float:
    return sum(_chance_of(trials, p, j) for j in range(k, trials + 1))


def _lower_tail(trials: int, p: float, k: int) -> float:
    return sum(_chance_of(trials, p, j) for j in range(k + 1))


def _most(trials: int, p: float, chance: float) -> int:
    """The least count whose upper tail is under `chance`: a count at it or over fails."""
    k = round(trials * p)
    while _upper_tail(trials, p, k) > chance:
        k += 1
    return k


def _fewest(trials: int, p: float, chance: float) -> int:
    """The greatest count whose lower tail is under `chance`: a count at it or under fails."""
    k = round(trials * p)
    while k >= 0 and _lower_tail(trials, p, k) > chance:
        k -= 1
    return k


def _z(chance: float) -> float:
    """The normal deviate whose two-sided tail is `chance`."""
    low, high = 0.0, 40.0
    while high - low > 1e-9:
        mid = (low + high) / 2
        if math.erfc(mid / math.sqrt(2)) > chance:
            low = mid
        else:
            high = mid
    return high


def _near_chance() -> float:
    """The chance two distinct uniform places are within `NEAR` of each other."""
    pairs = 2 * sum(FILES - k for k in range(1, NEAR + 1))
    return pairs / (FILES * (FILES - 1))


def _sampled_pairs() -> list[tuple[int, int]]:
    """Neighbours in row number, rows a power of two apart, and pairs drawn at random: indexes."""
    drawn = random.Random(5)
    pairs = [(row, row + 1) for row in range(FILES - 1)]
    pairs += [(row, row + (1 << j)) for j in range(1, 11) for row in range(0, FILES - (1 << j), 7)]
    pairs += [tuple(sorted(drawn.sample(range(FILES), 2))) for _ in range(1_000)]  # type: ignore[misc]
    return pairs


def test_every_files_place_is_uniform_across_seeds() -> None:
    shuffles = _shuffles(11, SEEDS, True)
    chance = ALPHA / (2 * FILES * BINS)
    fewest, most = _fewest(SEEDS, 1 / BINS, chance), _most(SEEDS, 1 / BINS, chance)
    width = FILES / BINS
    spread = FILES / math.sqrt(12 * SEEDS)
    z = _z(ALPHA / FILES)
    for row in range(FILES):
        places = [shuffle[row] for shuffle in shuffles]
        counts = [0] * BINS
        for place in places:
            counts[int(place // width)] += 1
        assert fewest < min(counts) and max(counts) < most, (row, counts, fewest, most)
        mean = sum(places) / SEEDS
        assert abs(mean - (FILES - 1) / 2) < z * spread, (row, mean)


def test_no_two_files_keep_company_more_than_chance_allows() -> None:
    shuffles = _shuffles(13, SEEDS, True)
    pairs = _sampled_pairs()
    near = _near_chance()
    most = _most(SEEDS, near, ALPHA / len(pairs))
    for a, b in pairs:
        apart = [abs(shuffle[a] - shuffle[b]) for shuffle in shuffles]
        together = sum(1 for d in apart if d <= NEAR)
        assert together < most, (a, b, together, most)
    # Pairs sharing no file, their distances pooled over the seeds, against the distance between
    # two independent uniform places (the Dvoretzky-Kiefer-Wolfowitz bound).
    files = list(range(FILES))
    random.Random(23).shuffle(files)
    disjoint = list(zip(files[0::2], files[1::2], strict=True))
    distances = sorted(abs(shuffle[a] - shuffle[b]) for shuffle in shuffles for a, b in disjoint)
    total = FILES * (FILES - 1)
    widest, below, at = 0.0, 0, 0
    for d in range(1, FILES):
        below += 2 * (FILES - d)
        while at < len(distances) and distances[at] <= d:
            at += 1
        widest = max(widest, abs(at / len(distances) - below / total))
    assert widest < math.sqrt(math.log(2 / ALPHA) / (2 * len(distances))), widest


def _ranked_together(one: tuple[int, ...], other: tuple[int, ...]) -> float:
    """Spearman's rank correlation of two shuffles: places are already ranks."""
    squares = sum((a - b) ** 2 for a, b in zip(one, other, strict=True))
    return 1 - 6 * squares / (FILES * (FILES * FILES - 1))


def test_two_shuffles_are_unrelated() -> None:
    consecutive = _shuffles(0, SEEDS, False)
    drawn = _shuffles(17, SEEDS, True)
    compared = [(consecutive[n], consecutive[n + 1]) for n in range(SEEDS - 1)]
    compared += [(drawn[n], drawn[n + 1]) for n in range(SEEDS - 1)]
    bound = _z(ALPHA / len(compared)) / math.sqrt(FILES - 1)
    for n, (one, other) in enumerate(compared):
        rho = _ranked_together(one, other)
        assert abs(rho) < bound, (n, rho, bound)


def test_no_two_shuffles_are_related_in_the_tail() -> None:
    # Many seed pairs on a smaller library: correlations past three and four deviations come no
    # more often than for independent shuffles, so no family of seeds shares an order.
    pairs, files = 1_500, 1_000
    drawn = random.Random(29)
    seeds = [drawn.randrange(SHUFFLE_MODULUS) for _ in range(pairs + 1)]
    with sqlite3.connect(":memory:") as connection:
        places = [_places(connection, seed, files) for seed in seeds]
    deviations = []
    for one, other in itertools.pairwise(places):
        squares = sum((a - b) ** 2 for a, b in zip(one, other, strict=True))
        rho = 1 - 6 * squares / (files * (files * files - 1))
        deviations.append(abs(rho) * math.sqrt(files - 1))
    for past in (3.0, 4.0):
        tail = math.erfc(past / math.sqrt(2))
        beyond = sum(1 for z in deviations if z > past)
        assert beyond < _most(pairs, tail, ALPHA / 2), (past, beyond)


def test_the_order_is_a_permutation_and_a_position_names_its_row() -> None:
    picked = random.Random(19)
    with sqlite3.connect(":memory:") as connection:
        for seed in [
            0,
            1,
            SHUFFLE_MODULUS - 1,
            *(picked.randrange(SHUFFLE_MODULUS) for _ in range(8)),
        ]:
            for files in (FILES, 5):
                binds = shuffle_binds(seed, files)
                span = binds["shuffle_mask"] + 1
                bound = {**binds, "top": span - 1}
                rows = connection.execute(_KEYS, bound)  # nosemgrep: sift-no-string-built-sql
                keys = [key for _, key in rows.fetchall()]
                assert sorted(keys) == list(range(span))
                read = connection.execute(_ROWS_AT, bound)  # nosemgrep: sift-no-string-built-sql
                back = read.fetchall()
                assert all(keys[row] == position for position, row in back)
                # The keys a place is counted from in memory are the engine's, row for row.
                counted = shuffle_keys(np.arange(span, dtype=np.int64), binds)
                assert counted.tolist() == keys
