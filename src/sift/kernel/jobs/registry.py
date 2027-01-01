# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue import JobHeld
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.jobs.worker_pool import Handler

log = get_logger(__name__)

_HANDLERS: dict[str, Handler] = {}


_NAMES: dict[str, str] = {}

_FAMILIES: dict[str, Family] = {}

_FOLLOWS: dict[str, str] = {}

_URGENCY: dict[str, int] = {}

_KEEPS_URGENCY: set[str] = set()

_NOT_GATED: set[str] = set()

_CARRIERS: set[str] = set()

_ALONE: set[str] = set()

_EXCLUSIVE: set[str] = set()

_WATCHED: set[str] = set()

_KEPT_FOR: set[str] = set()

_HANDS_OUT_WALKS: set[str] = set()

_TRAILS: set[str] = set()

_COUNTS: dict[str, str] = {}

_UNLISTED: set[str] = set()

_BY_ITSELF: set[str] = set()

_OUTLIVES_ITS_FILE: set[str] = set()


_GOES_WITH_ITS_FOLDER: set[str] = set()


_UNNAMED_MAKE: dict[str, Callable[[], Awaitable[Sequence[str]]]] = {}


def register_handler(
    job_type: str,
    handler: Handler,
    *,
    name: str,
    family: Family = Family.OTHER,
    alone: bool = False,
    follows: str | None = None,
    trails: bool = False,
    counts: str | None = None,
    urgency: int | None = None,
    keeps_urgency: bool = False,
    needs_ready: bool = True,
    carries_products: bool = False,
    unlisted: bool = False,
    by_itself: bool = False,
    exclusive: bool = False,
    watched: bool = False,
    outlives_its_file: bool = False,
    goes_with_its_folder: bool = False,
    unnamed_make: Callable[[], Awaitable[Sequence[str]]] | None = None,
) -> None:
    _refuse_registration(
        job_type, name=name, follows=follows, unlisted=unlisted, by_itself=by_itself, trails=trails
    )
    _HANDLERS[job_type] = handler
    _NAMES[job_type] = name
    _FAMILIES[job_type] = family
    _declare_claiming(
        job_type,
        follows=follows,
        urgency=urgency,
        keeps_urgency=keeps_urgency,
        needs_ready=needs_ready,
        carries_products=carries_products,
        alone=alone,
        watched=watched,
        outlives_its_file=outlives_its_file,
    )
    _UNNAMED_MAKE.pop(job_type, None)
    if unnamed_make is not None:
        _UNNAMED_MAKE[job_type] = unnamed_make
    _GOES_WITH_ITS_FOLDER.discard(job_type)
    if goes_with_its_folder:
        _GOES_WITH_ITS_FOLDER.add(job_type)
    _declare_listing(
        job_type,
        trails=trails,
        counts=counts,
        unlisted=unlisted,
        by_itself=by_itself,
        exclusive=exclusive,
    )


def _refuse_registration(
    job_type: str, *, name: str, follows: str | None, unlisted: bool, by_itself: bool, trails: bool
) -> None:
    if job_type in _HANDLERS:
        raise ValueError(f"a handler for job type {job_type!r} is already registered")
    if not name.strip():
        raise ValueError(f"job type {job_type!r} needs a name to show on screen")
    if follows == job_type:
        raise ValueError(f"job type {job_type!r} cannot follow itself")
    if unlisted and by_itself:
        raise ValueError(
            f"job type {job_type!r} is either upkeep that is never listed or work that runs by"
            " itself, not both"
        )
    if trails and follows is not None:
        raise ValueError(
            f"job type {job_type!r} trails everything, so it follows nothing in particular"
        )


def _declare_claiming(
    job_type: str,
    *,
    follows: str | None,
    urgency: int | None,
    keeps_urgency: bool,
    needs_ready: bool,
    carries_products: bool,
    alone: bool,
    watched: bool,
    outlives_its_file: bool,
) -> None:
    if follows is not None:
        _FOLLOWS[job_type] = follows
    else:
        _FOLLOWS.pop(job_type, None)
    if urgency is not None:
        _URGENCY[job_type] = urgency
    else:
        _URGENCY.pop(job_type, None)
    if keeps_urgency:
        _KEEPS_URGENCY.add(job_type)
    else:
        _KEEPS_URGENCY.discard(job_type)
    if needs_ready:
        _NOT_GATED.discard(job_type)
    else:
        _NOT_GATED.add(job_type)
    if carries_products:
        _CARRIERS.add(job_type)
    else:
        _CARRIERS.discard(job_type)
    if alone:
        _ALONE.add(job_type)
    else:
        _ALONE.discard(job_type)
    if watched:
        _WATCHED.add(job_type)
    else:
        _WATCHED.discard(job_type)
    if outlives_its_file:
        _OUTLIVES_ITS_FILE.add(job_type)
    else:
        _OUTLIVES_ITS_FILE.discard(job_type)


def _declare_listing(
    job_type: str,
    *,
    trails: bool,
    counts: str | None,
    unlisted: bool,
    by_itself: bool,
    exclusive: bool,
) -> None:
    if trails:
        _TRAILS.add(job_type)
    else:
        _TRAILS.discard(job_type)
    if counts is not None:
        _COUNTS[job_type] = counts
    else:
        _COUNTS.pop(job_type, None)
    if unlisted:
        _UNLISTED.add(job_type)
    else:
        _UNLISTED.discard(job_type)
    if by_itself:
        _BY_ITSELF.add(job_type)
    else:
        _BY_ITSELF.discard(job_type)
    if exclusive:
        _EXCLUSIVE.add(job_type)
    else:
        _EXCLUSIVE.discard(job_type)


def registered_handlers() -> dict[str, Handler]:
    return dict(_HANDLERS)


def registered_families() -> dict[str, Family]:
    return dict(_FAMILIES)


def counted_as(job_type: str) -> str:
    return _COUNTS.get(job_type) or _NAMES.get(job_type, job_type)


def counted_alike(job_type: str) -> set[str]:
    words = _COUNTS.get(job_type)
    return {one for one, said in _COUNTS.items() if said == words and one != job_type}


def registered_alone() -> set[str]:
    return set(_ALONE)


def gated_by_readiness(job_type: str) -> bool:
    return job_type not in _NOT_GATED


def unlisted_job_types() -> frozenset[str]:
    return frozenset(_UNLISTED)


def by_itself_job_types() -> frozenset[str]:
    return frozenset(_BY_ITSELF)


def exclusive_job_types() -> frozenset[str]:
    return frozenset(_EXCLUSIVE)


def watched_job_types() -> frozenset[str]:
    return frozenset(_WATCHED)


def keep_a_worker_for(job_type: str) -> None:
    _KEPT_FOR.add(job_type)


def kept_for_job_types() -> frozenset[str]:
    return frozenset(_KEPT_FOR)


def hands_out_walks(job_type: str) -> None:
    _HANDS_OUT_WALKS.add(job_type)


def walk_giving_job_types() -> frozenset[str]:
    return frozenset(_HANDS_OUT_WALKS)


def outliving_job_types() -> frozenset[str]:
    return frozenset(_OUTLIVES_ITS_FILE)


def folder_job_types() -> frozenset[str]:
    return frozenset(_GOES_WITH_ITS_FOLDER)


def registered_product_carriers() -> frozenset[str]:
    return frozenset(_CARRIERS)


async def made_by(job_type: str, named: Sequence[str]) -> tuple[str, ...]:
    unnamed = _UNNAMED_MAKE.get(job_type)
    if named or unnamed is None:
        return tuple(named)
    from sift.kernel.jobs.switchboard import one_reading

    try:
        async with one_reading():
            return tuple(await unnamed())
    except Exception:
        log.exception("jobs.unnamed_products_unread", job_type=job_type)
        return ()


async def products_of_job(job_type: str, payload: Mapping[str, Any]) -> tuple[str, ...] | None:
    if job_type not in _CARRIERS:
        return None
    named = payload.get("products")
    return await made_by(job_type, [str(one) for one in named] if isinstance(named, list) else ())


def registered_follows() -> dict[str, str]:
    return dict(_FOLLOWS)


def registered_urgency(job_type: str) -> int | None:
    return _URGENCY.get(job_type)


def keeps_its_urgency(job_type: str) -> bool:
    return job_type in _KEEPS_URGENCY


_HOLDS: dict[type[BaseException], float] = {}


def hold_on(error: type[BaseException], *, seconds: float) -> None:
    if seconds <= 0:
        raise ValueError("a hold needs a positive number of seconds")
    _HOLDS[error] = seconds


def held_for(error: BaseException) -> float | None:
    if isinstance(error, JobHeld):
        return error.retry_in
    for kind, seconds in _HOLDS.items():
        if isinstance(error, kind):
            return seconds
    return None


UNDECLARED_RANK = 1_000_000

TRAILING_RANK = UNDECLARED_RANK + 1


def claim_rank(job_type: str) -> int:
    if job_type in _TRAILS:
        return TRAILING_RANK
    if job_type not in _FOLLOWS:
        return UNDECLARED_RANK
    rank = 1
    seen = _FOLLOWS[job_type]
    while seen in _FOLLOWS:
        seen = _FOLLOWS[seen]
        rank += 1
        if rank > len(_FOLLOWS):
            raise ValueError(f"the job types {job_type!r} follows run in a circle")
    return rank


def in_claim_order(job_types: Sequence[str]) -> list[str]:
    return sorted(job_types, key=claim_rank)


def family_of(job_type: str) -> Family:
    return _FAMILIES.get(job_type, Family.OTHER)


def registered_job_names() -> dict[str, str]:
    return dict(_NAMES)


def job_name(job_type: str) -> str:
    return _NAMES.get(job_type, job_type)
