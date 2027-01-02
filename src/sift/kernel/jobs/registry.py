# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass
from typing import TYPE_CHECKING, Any, Concatenate

from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue import JobHeld
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.jobs.worker_pool import Handler

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class JobType:
    handler: Handler
    _: KW_ONLY
    name: str
    family: Family = Family.OTHER
    alone: bool = False
    follows: str | None = None
    trails: bool = False
    counts: str | None = None
    urgency: int | None = None
    keeps_urgency: bool = False
    needs_ready: bool = True
    carries_products: bool = False
    unlisted: bool = False
    by_itself: bool = False
    exclusive: bool = False
    watched: bool = False
    has_its_worker: bool = False
    hands_out_walks: bool = False
    outlives_its_file: bool = False
    goes_with_its_folder: bool = False
    unnamed_make: Callable[[], Awaitable[Sequence[str]]] | None = None


_TYPES: dict[str, JobType] = {}


def _registering[**P](record: Callable[P, JobType]) -> Callable[Concatenate[str, P], None]:
    def register(job_type: str, /, *args: P.args, **kwargs: P.kwargs) -> None:
        one = record(*args, **kwargs)
        _refuse_registration(job_type, one)
        _TYPES[job_type] = one

    return register


register_handler = _registering(JobType)


def _refuse_registration(job_type: str, one: JobType) -> None:
    if job_type in _TYPES:
        raise ValueError(f"a handler for job type {job_type!r} is already registered")
    if not one.name.strip():
        raise ValueError(f"job type {job_type!r} needs a name to show on screen")
    if one.follows == job_type:
        raise ValueError(f"job type {job_type!r} cannot follow itself")
    if one.unlisted and one.by_itself:
        raise ValueError(
            f"job type {job_type!r} is either upkeep that is never listed or work that runs by"
            " itself, not both"
        )
    if one.trails and one.follows is not None:
        raise ValueError(
            f"job type {job_type!r} trails everything, so it follows nothing in particular"
        )


def _those(claim: Callable[[JobType], bool]) -> frozenset[str]:
    return frozenset(job_type for job_type, one in _TYPES.items() if claim(one))


def handler_of(job_type: str) -> Handler | None:
    one = _TYPES.get(job_type)
    return None if one is None else one.handler


def registered_handlers() -> dict[str, Handler]:
    return {job_type: one.handler for job_type, one in _TYPES.items()}


def registered_families() -> dict[str, Family]:
    return {job_type: one.family for job_type, one in _TYPES.items()}


def counted_as(job_type: str) -> str:
    one = _TYPES.get(job_type)
    return job_type if one is None else one.counts or one.name


def counted_alike(job_type: str) -> frozenset[str]:
    one = _TYPES.get(job_type)
    if one is None or one.counts is None:
        return frozenset()
    return _those(lambda other: other.counts == one.counts) - {job_type}


def registered_alone() -> frozenset[str]:
    return _those(lambda one: one.alone)


def gated_by_readiness(job_type: str) -> bool:
    one = _TYPES.get(job_type)
    return one is None or one.needs_ready


def unlisted_job_types() -> frozenset[str]:
    return _those(lambda one: one.unlisted)


def by_itself_job_types() -> frozenset[str]:
    return _those(lambda one: one.by_itself)


def exclusive_job_types() -> frozenset[str]:
    return _those(lambda one: one.exclusive)


def watched_job_types() -> frozenset[str]:
    return _those(lambda one: one.watched)


def kept_for_job_types() -> frozenset[str]:
    return _those(lambda one: one.has_its_worker)


def walk_giving_job_types() -> frozenset[str]:
    return _those(lambda one: one.hands_out_walks)


def outliving_job_types() -> frozenset[str]:
    return _those(lambda one: one.outlives_its_file)


def folder_job_types() -> frozenset[str]:
    return _those(lambda one: one.goes_with_its_folder)


def registered_product_carriers() -> frozenset[str]:
    return _those(lambda one: one.carries_products)


async def made_by(job_type: str, named: Sequence[str]) -> tuple[str, ...]:
    one = _TYPES.get(job_type)
    if named or one is None or one.unnamed_make is None:
        return tuple(named)
    from sift.kernel.jobs.switchboard import one_reading

    try:
        async with one_reading():
            return tuple(await one.unnamed_make())
    except Exception:
        log.exception("jobs.unnamed_products_unread", job_type=job_type)
        return ()


async def products_of_job(job_type: str, payload: Mapping[str, Any]) -> tuple[str, ...] | None:
    one = _TYPES.get(job_type)
    if one is None or not one.carries_products:
        return None
    named = payload.get("products")
    return await made_by(job_type, [str(key) for key in named] if isinstance(named, list) else ())


def registered_follows() -> dict[str, str]:
    return {job_type: one.follows for job_type, one in _TYPES.items() if one.follows is not None}


def registered_urgency(job_type: str) -> int | None:
    one = _TYPES.get(job_type)
    return None if one is None else one.urgency


def keeps_its_urgency(job_type: str) -> bool:
    one = _TYPES.get(job_type)
    return one is not None and one.keeps_urgency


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
    one = _TYPES.get(job_type)
    if one is not None and one.trails:
        return TRAILING_RANK
    follows = registered_follows()
    if job_type not in follows:
        return UNDECLARED_RANK
    rank = 1
    seen = follows[job_type]
    while seen in follows:
        seen = follows[seen]
        rank += 1
        if rank > len(follows):
            raise ValueError(f"the job types {job_type!r} follows run in a circle")
    return rank


def in_claim_order(job_types: Sequence[str]) -> list[str]:
    return sorted(job_types, key=claim_rank)


def family_of(job_type: str) -> Family:
    one = _TYPES.get(job_type)
    return Family.OTHER if one is None else one.family


def registered_job_names() -> dict[str, str]:
    return {job_type: one.name for job_type, one in _TYPES.items()}


def job_name(job_type: str) -> str:
    one = _TYPES.get(job_type)
    return job_type if one is None else one.name
