# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job types the running code has claimed, and what each declared about itself."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue import JobHeld
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.jobs.worker_pool import Handler

log = get_logger(__name__)

# Process-global: which handlers exist is a property of the running code, not of a database.
_HANDLERS: dict[str, Handler] = {}


#: What each job type is called on screen, required where the handler is declared.
_NAMES: dict[str, str] = {}

#: Which long pass each job type belongs to, declared where the handler is (see `families`).
_FAMILIES: dict[str, Family] = {}

#: What each job type comes after, which orders one file's work. Not folded into the priority,
#: which would make the rank beat arrival across the whole library.
_FOLLOWS: dict[str, str] = {}

#: The most urgent a job type ever runs, as a priority number: a clamp, so a pass asked for two
#: ways keeps one urgency.
_URGENCY: dict[str, int] = {}

#: The job types whose settle keeps that urgency even when a run more urgent asked for it.
_KEEPS_URGENCY: set[str] = set()

#: The job types claimed whether or not their family can run here: coordinators of several products.
_NOT_GATED: set[str] = set()

#: The job types whose payload names the products a task makes, so a screen says whose work it is.
_CARRIERS: set[str] = set()

#: The job types that may only have one running: a whole-library pass run twice repeats itself.
_ALONE: set[str] = set()

#: The job types that have the whole queue to themselves: work that measures the machine.
_EXCLUSIVE: set[str] = set()

#: The job types a person starts and then watches, refused under a pause: a pause of every task
#: pressed after one started does not hold it. A pause naming the type still does.
_WATCHED: set[str] = set()

#: Short work that says what a walk will find, which the worker kept for it may take.
_KEPT_FOR: set[str] = set()

#: The job types that hand out a walk of every folder: pressed, one goes where a pressed walk does.
_HANDS_OUT_WALKS: set[str] = set()

#: The job types that go after every other piece of one file's work, declared or not.
_TRAILS: set[str] = set()

#: What one file of a kind of work is called under a bar: "files looked at for faces".
_COUNTS: dict[str, str] = {}

#: The machine's own upkeep (the update check, the backup), left off Activity's list.
_UNLISTED: set[str] = set()

#: The work that runs by itself as files arrive, left off Activity's list unless a run holds it.
_BY_ITSELF: set[str] = set()

#: The job types whose `asset_id` names the file the work came from, not what the work is on: they
#: still wait once that file has left the library.
_OUTLIVES_ITS_FILE: set[str] = set()


#: The job types about a library folder (`root_id`, and `folder_id` for one inside it), which are
#: let go while they wait once that folder has left the library.
_GOES_WITH_ITS_FOLDER: set[str] = set()


#: For a carrier whose payload may name no products: what such a task makes, asked as it is read.
#: The task asks the same switches when it runs, so an answer kept on the row would go stale.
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
    """Claim a job type and its on-screen name; each flag is the registry of the same name above."""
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
    """The registry, copied. Nothing mutates it through here."""
    return dict(_HANDLERS)


def registered_families() -> dict[str, Family]:
    """Which family every claimed job type belongs to, copied."""
    return dict(_FAMILIES)


def counted_as(job_type: str) -> str:
    """What one file of this work is called under a bar: its declared words, or its name."""
    return _COUNTS.get(job_type) or _NAMES.get(job_type, job_type)


def counted_alike(job_type: str) -> set[str]:
    """The other types whose files are counted in the same declared words: they do the same work."""
    words = _COUNTS.get(job_type)
    return {one for one, said in _COUNTS.items() if said == words and one != job_type}


def registered_alone() -> set[str]:
    """The job types that may only have one running at a time, copied. See `_ALONE`."""
    return set(_ALONE)


def gated_by_readiness(job_type: str) -> bool:
    """Whether this type waits for its family to be able to run here. See `_NOT_GATED`."""
    return job_type not in _NOT_GATED


def unlisted_job_types() -> frozenset[str]:
    """The job types left off Activity's list of what is happening now. See `_UNLISTED`."""
    return frozenset(_UNLISTED)


def by_itself_job_types() -> frozenset[str]:
    """The job types that run by themselves as files arrive. See `_BY_ITSELF`."""
    return frozenset(_BY_ITSELF)


def exclusive_job_types() -> frozenset[str]:
    """The job types that have the queue to themselves. See `_EXCLUSIVE`."""
    return frozenset(_EXCLUSIVE)


def watched_job_types() -> frozenset[str]:
    """The job types a pause of every task does not hold. See `_WATCHED`."""
    return frozenset(_WATCHED)


def keep_a_worker_for(job_type: str) -> None:
    """Declare short work a worker is kept for, so it never waits out the long work before it."""
    _KEPT_FOR.add(job_type)


def kept_for_job_types() -> frozenset[str]:
    """The job types a worker is kept for. See `_KEPT_FOR`."""
    return frozenset(_KEPT_FOR)


def hands_out_walks(job_type: str) -> None:
    """Declare work that hands out a walk of every folder. See `_HANDS_OUT_WALKS`."""
    _HANDS_OUT_WALKS.add(job_type)


def walk_giving_job_types() -> frozenset[str]:
    """The job types that hand out a walk of every folder, copied."""
    return frozenset(_HANDS_OUT_WALKS)


def outliving_job_types() -> frozenset[str]:
    """The job types that wait on after their file has gone. See `_OUTLIVES_ITS_FILE`."""
    return frozenset(_OUTLIVES_ITS_FILE)


def folder_job_types() -> frozenset[str]:
    """The job types let go with the library folder they are about. See `_GOES_WITH_ITS_FOLDER`."""
    return frozenset(_GOES_WITH_ITS_FOLDER)


def registered_product_carriers() -> frozenset[str]:
    """The job types whose payload names the products a task makes. See `_CARRIERS`."""
    return frozenset(_CARRIERS)


async def made_by(job_type: str, named: Sequence[str]) -> tuple[str, ...]:
    """Whose work a row of this type is, by its products: those it names, else what a task of its
    type makes with none named. Says whose it is and never decides what is made."""
    unnamed = _UNNAMED_MAKE.get(job_type)
    if named or unnamed is None:
        return tuple(named)
    # Here, not at the top: the switchboard is above the registry.
    from sift.kernel.jobs.switchboard import one_reading

    try:
        async with one_reading():
            return tuple(await unnamed())
    except Exception:
        log.exception("jobs.unnamed_products_unread", job_type=job_type)
        return ()


async def products_of_job(job_type: str, payload: Mapping[str, Any]) -> tuple[str, ...] | None:
    """`made_by` for one job, or None for a job that is not a carrier."""
    if job_type not in _CARRIERS:
        return None
    named = payload.get("products")
    return await made_by(job_type, [str(one) for one in named] if isinstance(named, list) else ())


def registered_follows() -> dict[str, str]:
    """What each job type that declared one comes after, copied. See `_FOLLOWS`."""
    return dict(_FOLLOWS)


def registered_urgency(job_type: str) -> int | None:
    """The most urgent this type ever runs, or None for a type that never said. See `_URGENCY`."""
    return _URGENCY.get(job_type)


def keeps_its_urgency(job_type: str) -> bool:
    """Whether a settle of this type keeps its declared urgency. See `_KEEPS_URGENCY`."""
    return job_type in _KEEPS_URGENCY


#: Failures that mean this machine cannot do the work just now, and how many seconds to hold it.
_HOLDS: dict[type[BaseException], float] = {}


def hold_on(error: type[BaseException], *, seconds: float) -> None:
    """Declare a failure that holds a job for `seconds` instead of failing it. See `_HOLDS`."""
    if seconds <= 0:
        raise ValueError("a hold needs a positive number of seconds")
    _HOLDS[error] = seconds


def held_for(error: BaseException) -> float | None:
    """How long this failure holds its job, or None where it is an ordinary failure."""
    if isinstance(error, JobHeld):
        return error.retry_in
    for kind, seconds in _HOLDS.items():
        if isinstance(error, kind):
            return seconds
    return None


#: Where a job type that declared nothing sorts: last, so a declaration elsewhere moves nothing.
UNDECLARED_RANK = 1_000_000

#: Where a type that trails sorts: after even the types that declared nothing. See `_TRAILS`.
TRAILING_RANK = UNDECLARED_RANK + 1


def claim_rank(job_type: str) -> int:
    """How far down its declared chain a job type sits; a cycle across features is refused."""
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
    """These job types in the order their work should be handed out, stable for the undeclared."""
    return sorted(job_types, key=claim_rank)


def family_of(job_type: str) -> Family:
    """Which family one job type belongs to; `OTHER` for a type nothing has claimed."""
    return _FAMILIES.get(job_type, Family.OTHER)


def registered_job_names() -> dict[str, str]:
    """What every claimed job type is called on screen, copied."""
    return dict(_NAMES)


def job_name(job_type: str) -> str:
    """What one job type is called, or its own name for a row a newer version left behind."""
    return _NAMES.get(job_type, job_type)
