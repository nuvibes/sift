# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from sift.kernel.access import Viewer
from sift.kernel.access.sentences import said
from sift.kernel.content import ContentStore, LibraryStore, VerdictProduct, lacks_fingerprint
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.when import day_of
from sift.kernel.wire import pieces_of
from sift.kernel.workbench import Band, Summary, Workbench
from sift.slices.insights.metrics import rows_of
from sift.slices.insights.models import Figure
from sift.slices.insights.path_models import Goal, LearningPath, Path
from sift.slices.insights.recaps_models import KeptCard, RecapHead
from sift.slices.insights.store import (
    RecapRow,
    day_bounds,
    local_today,
    recaps_of,
    write_recap,
)

log = get_logger(__name__)


async def _first_root(library: LibraryStore) -> int | None:
    return min((root.created_at for root in await library.roots()), default=None)


_FIRST_SCAN = """
SELECT finished_at AS at FROM work_runs
 WHERE family = ? AND finished_at IS NOT NULL AND stopped = 0
 ORDER BY started_at
 LIMIT 1
"""

_FIRST_DECISION_ON = """
SELECT decided_at AS at FROM workbench_decisions
 WHERE actor_id = ? AND queue = ?
 ORDER BY decided_at
 LIMIT 1
"""

_FIRST_VIEW = """
SELECT last_viewed_at AS at FROM asset_user_state
 WHERE user_id = ? AND last_viewed_at IS NOT NULL
 ORDER BY last_viewed_at
 LIMIT 1
"""

_FIRST_OPINION = """
SELECT MIN(at) AS at FROM (
  SELECT at FROM (SELECT o.at FROM opinions o
                   WHERE o.user_id = ? AND o.kind IN ('rating', 'favorite')
                   ORDER BY o.at LIMIT 1)
  UNION ALL
  SELECT at FROM (SELECT s.updated_at AS at FROM asset_user_state s
                   WHERE s.user_id = ? AND (s.favorite = 1 OR s.rating IS NOT NULL)
                   LIMIT 1)
)
"""

_FIRST_COLLECTION = """
SELECT MIN(created_at) AS at FROM collections
 WHERE (created_by_kind = 'user' AND created_by_user_id = ?)
    OR (created_by_kind IS NULL AND owner_id = ?)
"""

_FIRST_ENRICHED = """
SELECT decided_at AS at FROM workbench_decisions
 WHERE actor_id = ? AND verb = 'enriched'
 ORDER BY decided_at
 LIMIT 1
"""

_FIRST_KEPT_FILTER = """
SELECT created_at AS at FROM saved_searches WHERE user_id = ? ORDER BY id LIMIT 1
"""

_FIRST_LOOP = """
SELECT MIN(created_at) AS at FROM loops WHERE created_by = ?
"""

_FIRST_THEATER = """
SELECT started_at AS at FROM theater_sessions WHERE user_id = ? ORDER BY started_at LIMIT 1
"""

_FIRST_DOWNLOAD = """
SELECT finished_at AS at FROM downloads
 WHERE asset_id IS NOT NULL AND finished_at IS NOT NULL
 ORDER BY finished_at
 LIMIT 1
"""

FACES_DECISIONS = "identified"

FOLDERS_DECISIONS = "folders"


@dataclass(frozen=True, slots=True)
class GoalRule:
    id: str
    title: str
    help: str
    href: str
    statement: str | None
    admins: bool
    binds: tuple[str, ...] = ()
    asks: Callable[[LibraryStore], Awaitable[int | None]] | None = None

    @property
    def milestone(self) -> bool:
        return self.statement is None and self.asks is None


def _milestone(name: str, title: str, help_: str, href: str, *, admins: bool) -> GoalRule:
    return GoalRule(name, title, help_, href, None, admins=admins)


GOALS: tuple[GoalRule, ...] = (
    GoalRule(
        "add_library",
        "Add your library",
        "Choose the folders that contain your photos and videos. Sift doesn't move or"
        " change your files. Adding your first folder also benchmarks the computer"
        " running Sift to find the fastest settings.",
        "/settings/library",
        None,
        admins=True,
        asks=_first_root,
    ),
    GoalRule(
        "first_scan",
        "Scan your library",
        "Scan your folders so your files appear in Sift.",
        "/settings/tasks",
        _FIRST_SCAN,
        admins=True,
        binds=(Family.SCAN.value,),
    ),
    GoalRule(
        "name_face",
        "Name a face",
        "Name a face on Organize, and Sift finds the same Person in your other files.",
        "/organize/faces",
        _FIRST_DECISION_ON,
        admins=True,
        binds=("user", FACES_DECISIONS),
    ),
    GoalRule(
        "review_folder",
        "Review a folder",
        "Organize asks you who or what a folder is named after. When you answer, Sift"
        " adds the folder's files to the Person or Site.",
        "/organize/folders",
        _FIRST_DECISION_ON,
        admins=True,
        binds=("user", FOLDERS_DECISIONS),
    ),
    GoalRule(
        "view_something",
        "View a file",
        "Open any file. Insights tracks what you view, and only you can see your Insights.",
        "/browse",
        _FIRST_VIEW,
        admins=False,
        binds=("user",),
    ),
    GoalRule(
        "star_or_rate",
        "Rate a file or add the file to favorites",
        "Click the heart to add a file to your Favorites, or the stars to rate the"
        " file. You can then filter by Favorites or rating.",
        "/browse",
        _FIRST_OPINION,
        admins=False,
        binds=("user", "user"),
    ),
    GoalRule(
        "create_collection",
        "Create a Collection",
        "Create a list of files that belong together, in any order you want.",
        "/collections",
        _FIRST_COLLECTION,
        admins=True,
        binds=("user", "user"),
    ),
    GoalRule(
        "ask_stash_box",
        "Ask a stash-box (optional)",
        "A stash-box is an online database that can identify the People and Site in a"
        " file. Add one in Settings > Stash-boxes.",
        "/settings/stash-boxes",
        _FIRST_ENRICHED,
        admins=True,
        binds=("user",),
    ),
    GoalRule(
        "keep_filter",
        "Save a filter",
        "Save the filters you use often, and apply a saved filter with one click.",
        "/browse",
        _FIRST_KEPT_FILTER,
        admins=False,
        binds=("user",),
    ),
    GoalRule(
        "make_loop",
        "Create a Loop",
        "Save your favorite part of a video to play on repeat.",
        "/loops",
        _FIRST_LOOP,
        admins=False,
        binds=("user",),
    ),
    GoalRule(
        "open_theater",
        "Watch in Theater",
        "Theater plays up to four files side by side.",
        "/theater",
        _FIRST_THEATER,
        admins=False,
        binds=("user",),
    ),
    GoalRule(
        "first_download",
        "Download a file",
        "Open Downloads and paste a link to add files to your library.",
        "/downloads",
        _FIRST_DOWNLOAD,
        admins=True,
    ),
    _milestone(
        "library_fingerprinted",
        "Fingerprint every file",
        "Sift uses fingerprints to detect duplicates. It creates them automatically after a scan.",
        "/settings/tasks",
        admins=True,
    ),
    _milestone(
        "faces_100",
        "Name 100 faces",
        "Each face you name helps Sift recognize that Person.",
        "/organize/faces",
        admins=True,
    ),
    _milestone(
        "faces_1000",
        "Name 1,000 faces",
        "The more faces you name, the more People Sift can recognize automatically.",
        "/organize/faces",
        admins=True,
    ),
    _milestone(
        "queue_emptied",
        "Finish a card on Organize",
        "Answer every question on one card.",
        "/organize",
        admins=True,
    ),
    _milestone(
        "year_of_sift",
        "A year of Sift",
        "You reach this a year after you first opened a file in Sift.",
        "/insights",
        admins=False,
    ),
)

GOAL_BY_ID: dict[str, GoalRule] = {rule.id: rule for rule in GOALS}


@dataclass(frozen=True, slots=True)
class PathRule:
    id: str
    title: str
    sentence: str
    goals: tuple[str, ...]


PATHS: tuple[PathRule, ...] = (
    PathRule(
        "set_up",
        "Set up your library",
        "Choose where your files are, so you can browse and search your library.",
        ("add_library", "first_scan", "library_fingerprinted", "ask_stash_box", "first_download"),
    ),
    PathRule(
        "watch",
        "Watch and keep",
        "Watch your files and save your favorites.",
        (
            "view_something",
            "star_or_rate",
            "make_loop",
            "create_collection",
            "keep_filter",
            "open_theater",
            "year_of_sift",
        ),
    ),
    PathRule(
        "organize",
        "Organize with Sift",
        "Review decisions on Organize to sort your files by Person, username and Site.",
        ("review_folder", "name_face", "faces_100", "queue_emptied", "faces_1000"),
    ),
)


async def goals_of(
    database: Database, viewer: Viewer, *, library: LibraryStore, frozen: dict[str, int]
) -> dict[str, Goal]:
    goals: dict[str, Goal] = {}
    for rule in GOALS:
        if rule.admins and not viewer.is_admin:
            continue
        if rule.milestone:
            at = frozen.get(rule.id)
        elif rule.asks is not None:
            at = await rule.asks(library)
        else:
            params = tuple(viewer.id if one == "user" else one for one in rule.binds)
            row = await database.fetch_one(str(rule.statement), params)
            at = None if row is None or row["at"] is None else int(row["at"])
        goals[rule.id] = Goal(
            id=rule.id,
            title=rule.title,
            help=pieces_of(said(rule.help)),
            done=at is not None,
            done_at=at,
            href=rule.href,
        )
    return goals


def paths_of(goals: dict[str, Goal]) -> list[LearningPath]:
    out: list[LearningPath] = []
    for rule in PATHS:
        held = [goals[name] for name in rule.goals if name in goals]
        if held:
            out.append(
                LearningPath(
                    id=rule.id,
                    title=rule.title,
                    sentence=pieces_of(said(rule.sentence)),
                    goals=held,
                )
            )
    return out


WORK_BANDS: frozenset[Band] = frozenset({Band.DECISION, Band.CLEANUP})


@dataclass(slots=True)
class Card:
    lead: Summary
    names: list[str] = field(default_factory=list)
    count: int = 0

    @property
    def title(self) -> str:
        return (self.lead.group_title if len(self.names) > 1 else None) or self.lead.title


def cards_of(queues: Sequence[Summary]) -> list[Card]:
    cards: list[Card] = []
    by_group: dict[str, Card] = {}
    for queue in queues:
        if not queue.pending:
            continue
        joined = by_group.get(queue.group) if queue.group else None
        if joined is not None:
            joined.names.append(queue.name)
            joined.count += queue.count
            continue
        card = Card(lead=queue, names=[queue.name], count=queue.count)
        cards.append(card)
        if queue.group:
            by_group[queue.group] = card
    for queue in queues:
        if queue.pending or not queue.group:
            continue
        found = by_group.get(queue.group)
        if found is not None:
            found.names.append(queue.name)
    return cards


FACES_MILESTONES: tuple[tuple[int, str], ...] = ((100, "faces_100"), (1000, "faces_1000"))

ACHIEVEMENTS: dict[str, str] = {
    "faces_100": "100 faces named",
    "faces_1000": "1,000 faces named",
    "queue_emptied": "Nothing left to decide",
    "library_fingerprinted": "Every file fingerprinted",
    "year_of_sift": "A year of Sift",
}

PREFIX = "achievement:"

_FIRST_PLAY = "SELECT MIN(started_at) AS at FROM plays WHERE user_id = ?"

_DECIDED_ON = """
SELECT COUNT(*) AS n, MAX(decided_at) AS at FROM workbench_decisions
 WHERE actor_id = ? AND queue IN (SELECT value FROM json_each(?)) AND reversed_at IS NULL
"""

_ROLE = "SELECT role FROM users WHERE id = ?"
_LAST_FINGERPRINT_RUN = """
SELECT MAX(finished_at) AS at FROM work_runs
 WHERE finished_at IS NOT NULL
   AND (family = ? OR (json_valid(products) AND json_extract(products, '$.fingerprints.n') > 0))
"""

_EPOCH_DAY = date(2020, 1, 1)


def in_words(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def achievement_head(row: RecapRow) -> RecapHead | None:
    name = row.period.removeprefix(PREFIX)
    if not row.period.startswith(PREFIX) or name not in ACHIEVEMENTS:
        return None
    return RecapHead(
        id=row.id,
        period=row.period,
        title=ACHIEVEMENTS[name],
        span=in_words(day_of(row.made_at)),
        made_at=row.made_at,
        seen_at=row.seen_at,
        cards=1,
    )


@dataclass(frozen=True, slots=True)
class Reached:
    name: str
    day: date
    statement: str
    label: str
    value: int


async def freeze(database: Database, user_id: str, reached: Reached) -> None:
    card = KeptCard(
        id=new_id(),
        kind="achievement",
        statement=pieces_of(said(reached.statement)),
        figure=Figure(label=reached.label, value=reached.value, unit="count"),
    )
    await write_recap(
        database,
        user_id,
        PREFIX + reached.name,
        json.dumps([card.model_dump(mode="json")]),
        made_at=day_bounds(reached.day)[0],
    )
    log.info("insights.achievement", user_id=user_id, name=reached.name)


async def faces_named_by(database: Database, user_id: str, day: date) -> int:
    _start, end = day_bounds(day)
    found = await rows_of(
        "faces_named",
        database.fetch_all,
        {"user": user_id, "start": 0, "end": end, "views": "[]", "hidden": "[]"},
    )
    return sum(int(row["whole"]) for row in found)


async def faces_milestones(
    database: Database, user_id: str, today: date, frozen: set[str]
) -> list[Reached]:
    wanted = [(figure, name) for figure, name in FACES_MILESTONES if name not in frozen]
    if not wanted:
        return []
    total = await faces_named_by(database, user_id, today)
    reached: list[Reached] = []
    for figure, name in wanted:
        if total < figure:
            continue
        low, high = _EPOCH_DAY, today
        while low < high:
            middle = low + timedelta(days=(high - low).days // 2)
            if await faces_named_by(database, user_id, middle) >= figure:
                high = middle
            else:
                low = middle + timedelta(days=1)
        reached.append(
            Reached(name, low, f"You named your {figure:,}th face.", "Faces named", figure)
        )
    return reached


async def year_of_sift(database: Database, user_id: str, today: date) -> Reached | None:
    row = await database.fetch_one(_FIRST_PLAY, (user_id,))
    if row is None or row["at"] is None:
        return None
    first = day_of(int(row["at"]))
    try:
        came_round = first.replace(year=first.year + 1)
    except ValueError:
        came_round = date(first.year + 1, 3, 1)
    if came_round > today:
        return None
    return Reached(
        "year_of_sift",
        came_round,
        f"A year ago you first opened a file in Sift, on {in_words(first)}.",
        "Years",
        1,
    )


async def queue_emptied(database: Database, user_id: str, cards: Sequence[Card]) -> Reached | None:
    for card in cards:
        if card.count > 0 or card.lead.band not in WORK_BANDS:
            continue
        row = await database.fetch_one(_DECIDED_ON, (user_id, json.dumps(card.names)))
        if row is None or not row["n"]:
            continue
        return Reached(
            "queue_emptied",
            day_of(int(row["at"])),
            f"Nothing left to decide in {card.title}.",
            "Questions answered",
            int(row["n"]),
        )
    return None


async def library_fingerprinted(
    database: Database, content: ContentStore, today: date
) -> Reached | None:
    files = await content.asset_count()
    if not files:
        return None
    lacking = await content.count_lacking([lacks_fingerprint()])
    if lacking.files or await content.coming_count(VerdictProduct.FINGERPRINTS.value):
        return None
    run = await database.fetch_one(_LAST_FINGERPRINT_RUN, (Family.FINGERPRINT.value,))
    day = today if run is None or run["at"] is None else day_of(int(run["at"]))
    return Reached(
        "library_fingerprinted",
        day,
        "Sift fingerprinted every file in your library.",
        "Files",
        files,
    )


async def frozen_names(database: Database, user_id: str) -> set[str]:
    return set(await frozen_at(database, user_id))


async def frozen_at(database: Database, user_id: str) -> dict[str, int]:
    return {
        row.period.removeprefix(PREFIX): row.made_at
        for row in await recaps_of(database, user_id)
        if row.period.startswith(PREFIX)
    }


async def make_due(
    database: Database, user_id: str, today: date, *, content: ContentStore
) -> list[str]:
    frozen = await frozen_names(database, user_id)
    found: list[Reached] = await faces_milestones(database, user_id, today, frozen)
    if "year_of_sift" not in frozen:
        year = await year_of_sift(database, user_id, today)
        if year is not None:
            found.append(year)
    if "library_fingerprinted" not in frozen:
        role = await database.fetch_one(_ROLE, (user_id,))
        if role is not None and str(role["role"]) == "admin":
            whole = await library_fingerprinted(database, content, today)
            if whole is not None:
                found.append(whole)
    for one in found:
        await freeze(database, user_id, one)
    return [one.name for one in found]


class PathService:
    def __init__(
        self,
        database: Database,
        workbench: Workbench,
        *,
        library: LibraryStore,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._workbench = workbench
        self._library = library
        self._now = now

    async def summary(self, viewer: Viewer) -> Path:
        today = local_today(self._now())
        frozen = await frozen_names(self._db, viewer.id)
        found = await faces_milestones(self._db, viewer.id, today, frozen)
        if "year_of_sift" not in frozen:
            year = await year_of_sift(self._db, viewer.id, today)
            if year is not None:
                found.append(year)
        if "queue_emptied" not in frozen:
            emptied = await queue_emptied(self._db, viewer.id, await self._cards(viewer))
            if emptied is not None:
                found.append(emptied)
        for one in found:
            await freeze(self._db, viewer.id, one)
        goals = await goals_of(
            self._db, viewer, library=self._library, frozen=await frozen_at(self._db, viewer.id)
        )
        return Path(paths=paths_of(goals))

    async def _cards(self, viewer: Viewer) -> list[Card]:
        if not viewer.is_admin:
            return []
        board = await self._workbench.kept(viewer)
        if board is None:
            return []
        cards = cards_of(board)
        for card in cards:
            for name in self._workbench.recorded_under(card.lead.group):
                if name not in card.names:
                    card.names.append(name)
        return cards
