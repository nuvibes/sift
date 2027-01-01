# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access import (
    viewer_leftover,
    visibility_arrivals,
    visibility_by_media,
    visibility_by_viewed,
    visibility_deferred,
    visibility_due,
    visibility_hiding,
    visibility_made,
    visibility_moving,
    visibility_newest,
    visibility_owing,
    visibility_panel,
    visibility_refill,
    visibility_settled,
    visibility_sums,
    visibility_triggers,
    visibility_walls,
)
from sift.kernel.access.visibility_by_link import SLICE_TABLES, WAYS
from sift.kernel.access.visibility_by_link import EnrichedWay as EnrichedWay
from sift.kernel.access.visibility_by_link import NamedBy as NamedBy
from sift.kernel.access.visibility_kinds import (
    _DROP_ONE_USER_KIND,
    _EVERY_USER,
    _FOLDER_KIND,
    _LOOP_KIND,
    _SITE_KIND,
    PAIRED,
    _counted,
    _each_kind,
    _each_pair,
    _every_kind_joined,
    _one_user_kind_fill,
)
from sift.kernel.access.visibility_kinds import WAITING_FACES_KIND as WAITING_FACES_KIND
from sift.kernel.access.visibility_kinds import Counted as Counted
from sift.kernel.access.visibility_kinds import counted as counted
from sift.kernel.access.visibility_settled import RUN as _RUN
from sift.kernel.access.visibility_settled import RUN_USER as _RUN_USER
from sift.kernel.access.visibility_tables import (
    _ADD_COLUMN,
    _ANCESTRY_CHECK,
    _ANCESTRY_DIFFERENCES,
    _CLEAR_ANCESTRY,
    _CLEAR_ENTITY_COUNTS,
    _CLEAR_PAIR_COUNTS,
    _CLEAR_PARTNER_COUNTS,
    _CLEAR_PENDING,
    _CLEAR_PLACES,
    _CLEAR_ROWS,
    _CLEAR_STATS,
    _COUNTS_EMPTIED,
    _COUNTS_GIVEN_ONE,
    _COUNTS_TAKEN_ONE,
    _CREATE_ANCESTRY_INDEX,
    _CREATE_CONCEALED_INDEX,
    _CREATE_ENTITY_COUNTS,
    _CREATE_FOLDER_ANCESTRY,
    _CREATE_PAIR_COUNTS,
    _CREATE_PAIR_COUNTS_B_INDEX,
    _CREATE_PAIR_COUNTS_EMPTY_INDEX,
    _CREATE_PARTNER_COUNTS,
    _CREATE_PENDING,
    _CREATE_PLACES,
    _CREATE_VIEWER_ASSETS,
    _CREATE_VIEWER_STATS,
    _DELETE_STAGED,
    _DIFFERENCES,
    _DROP_KIND_COUNTS,
    _DROP_KIND_PAIRS,
    _DROP_USER_COUNTS,
    _DROP_USER_PAIRS,
    _DROP_USER_ROWS,
    _DROP_USER_STATS,
    _EMPTY_EXPECTED_ROWS,
    _ENTITY_COUNT_DIFFERENCES,
    _ENTITY_COUNT_ROWS_ONE,
    _EVERY_USER_EVERY_FILE,
    _EVERY_USER_EVERY_PLACE,
    _FILL_ANCESTRY,
    _FILL_ENTITY_COUNTS,
    _FILL_PAIR_COUNTS,
    _FILL_PARTNER_COUNTS,
    _FILL_STATS,
    _INSERT_ROWS,
    _ONE_USER_EVERY_FILE,
    _ONE_USER_EVERY_PLACE,
    _PAIR_COUNT_DIFFERENCES,
    _PAIR_COUNT_ROWS_ONE,
    _PAIRS_EMPTIED,
    _PAIRS_GIVEN_ONE,
    _PAIRS_TAKEN_ONE,
    _PARTNER_COUNT_DIFFERENCES,
    _STAGE_PAIRS,
    _STAGED,
    _STAGED_PLACES,
    _STATS_DIFFERENCES,
    _STATS_GIVEN,
    _STATS_TAKEN,
    _TRIGGERS_PRESENT,
    _USER_SCOPE,
    _USER_STATS,
    _filled,
)
from sift.kernel.access.visibility_tables import Watched as Watched
from sift.kernel.access.visibility_triggers import _changed as _changed
from sift.kernel.access.visibility_triggers import _not_already_held as _not_already_held
from sift.kernel.access.visibility_triggers import _trigger as _trigger
from sift.kernel.access.visibility_triggers import _update_columns as _update_columns
from sift.kernel.access.visibility_triggers import _watching as _watching
from sift.kernel.access.visibility_verdict import _PLACE_ROWS, _VERDICT_ROWS
from sift.kernel.db import (
    Connection,
    DatabaseError,
    add_schema_dependency,
    after_boot,
    register_schema_initializer,
    register_schema_invariant,
)
from sift.kernel.log import get_logger
from sift.kernel.migrations import column_exists

log = get_logger(__name__)


COMPONENT = "visibility"
VERSION = 56


def _agree_on_keys(new: Watched) -> None:
    for held in (on for one in _counted for on in one.watched()):
        if held.table == new.table and set(held.keys) != set(new.keys):
            raise ValueError(f"counted kinds on {new.table!r} disagree about the table's keys")


def register_enriched(way: EnrichedWay, *, component: str) -> None:
    if way.on.table in WAYS:
        raise ValueError(f"a file is already known to be enriched off {way.on.table!r}")
    if not way.on.keys:
        raise ValueError(f"a way on {way.on.table!r} must declare the table's keys")
    _agree_on_keys(way.on)
    WAYS[way.on.table] = way
    new = visibility_by_media.enriched_now()
    _counted[[one.kind for one in _counted].index(new.kind)] = new
    add_schema_dependency(COMPONENT, component)
    _built.cache_clear()
    _due_views.cache_clear()


def register_counted(new: Counted, *, component: str) -> None:
    if any(one.kind == new.kind for one in _counted):
        raise ValueError(f"a counted kind named {new.kind!r} is already known")
    if not new.keys:
        raise ValueError(f"a counted kind on {new.table!r} must declare the table's keys")
    for on in new.watched():
        _agree_on_keys(on)
    _counted.append(new)
    add_schema_dependency(COMPONENT, component)
    _built.cache_clear()
    _due_views.cache_clear()


_FILL_STAGED_PLACES = _filled(_PLACE_ROWS, PLACES=_STAGED_PLACES)

_INSERT_STAGED = _filled(_INSERT_ROWS, ROWS=_filled(_VERDICT_ROWS, PAIRS=_STAGED))


@dataclass(frozen=True)
class _Recompute:
    taken: tuple[str, ...]
    given: tuple[str, ...]
    fill_entity_counts: str
    fill_pair_counts: str
    fill_apart: tuple[tuple[str, str], ...]
    moving: tuple[tuple[str, tuple[str, ...]], ...] = ()
    version_13: bool = False

    def take(self) -> list[str]:
        return list(self.taken) if self.version_13 else [visibility_settled.TOUCH_CALL]

    def give(self) -> list[str]:
        return list(self.given) if self.version_13 else [visibility_settled.ROWS_CALL]

    def split(
        self, pairs: str, *, table: str = "", plain: bool = False
    ) -> tuple[list[str], list[str]]:
        stage = [_CLEAR_PENDING, _filled(_STAGE_PAIRS, PAIRS=pairs)]
        decided = table in visibility_settled.decided_by() and not plain
        if self.version_13 or decided or not table:
            return [*stage, *self.take()], self.give()
        touch = _filled(_RUN, STEP=visibility_settled.TOUCH + "_" + table)
        return [*stage, touch, _CLEAR_PENDING], [_CLEAR_PENDING]

    def whole(self, pairs: str) -> list[str]:
        before, after = self.split(pairs)
        if self.version_13:
            return before + after
        steps = (visibility_settled.SETTLE, visibility_settled.ANSWERS, visibility_settled.SETTLED)
        return [*before[:2], *(_filled(_RUN, STEP=step) for step in steps)]

    def owing(
        self,
        pairs: str,
        *,
        row: str = "",
        widening: str | None = None,
        narrowing: str | None = None,
        withdrawn: str | None = None,
    ) -> list[str]:
        return visibility_settled.owing(
            self, pairs, row=row, widening=widening, narrowing=narrowing, withdrawn=withdrawn
        )

    def going(self, pairs: str) -> list[str]:
        return visibility_settled.going(self, pairs)

    def user(self, user: str) -> list[str]:
        return self.rebuilt(user) if self.version_13 else [_filled(_RUN_USER, USER=user)]

    def rebuilt(self, user: str) -> list[str]:
        return [
            _filled(_DROP_USER_STATS, USER=user),
            _filled(_DROP_USER_COUNTS, USER=user),
            _filled(_DROP_USER_PAIRS, USER=user),
            _filled(_DROP_USER_ROWS, USER=user),
            _CLEAR_PLACES,
            _filled(_filled(_PLACE_ROWS, PLACES=_ONE_USER_EVERY_PLACE), USER=user),
            _filled(_INSERT_USER_ROWS, USER=user),
            _CLEAR_PLACES,
            _filled(_USER_STATS, USER=user),
            _filled(_filled(self.fill_entity_counts, SCOPE=_USER_SCOPE), USER=user),
            *(
                _filled(fill if self.version_13 else _RUN_USER_PART, USER=user, PART=part)
                for part, fill in self.user_parts().items()
            ),
            *([] if self.version_13 else [visibility_newest.filled(user)]),
            _filled(_filled(self.fill_pair_counts, SCOPE=_USER_SCOPE), USER=user),
        ]

    def user_parts(self) -> dict[str, str]:
        return {part: _filled(fill, SCOPE=_USER_SCOPE) for part, fill in self.fill_apart}


_RUN_USER_PART = "INSERT INTO visibility_step_user<<PART>> (user_id) VALUES (<<USER>>)"


def _recompute_for(
    kinds: Sequence[Counted],
    pairs: Sequence[tuple[Counted, Counted]],
    fill_entity_counts: str,
    fill_pair_counts: str,
    fill_apart: tuple[tuple[str, str], ...],
) -> _Recompute:
    return _Recompute(
        taken=(
            _STATS_TAKEN,
            *_each_kind(_COUNTS_TAKEN_ONE, kinds),
            *_each_pair(_PAIRS_TAKEN_ONE, pairs),
            _DELETE_STAGED,
        ),
        given=(
            _CLEAR_PLACES,
            _FILL_STAGED_PLACES,
            _INSERT_STAGED,
            _STATS_GIVEN,
            *_each_kind(_COUNTS_GIVEN_ONE, kinds),
            _COUNTS_EMPTIED,
            *_each_pair(_PAIRS_GIVEN_ONE, pairs),
            _PAIRS_EMPTIED,
            _CLEAR_PLACES,
            _CLEAR_PENDING,
        ),
        fill_entity_counts=fill_entity_counts,
        fill_pair_counts=fill_pair_counts,
        fill_apart=fill_apart,
        moving=visibility_settled.moving(kinds, pairs),
    )


_INSERT_USER_ROWS = _filled(_INSERT_ROWS, ROWS=_filled(_VERDICT_ROWS, PAIRS=_ONE_USER_EVERY_FILE))


@dataclass(frozen=True)
class _Built:
    recompute: _Recompute
    fill_every_entity_count: str
    entity_count_differences: str
    fill_every_pair_count: str
    pair_count_differences: str
    fill_loop_counts: tuple[str, ...]
    fill_site_counts: tuple[str, ...]
    triggers: tuple[tuple[str, str, str], ...]
    version_13_triggers: tuple[tuple[str, str, str], ...]
    drop_triggers: tuple[str, ...]


@functools.cache
def _built() -> _Built:
    kinds = counted()
    rows = _every_kind_joined(_ENTITY_COUNT_ROWS_ONE, kinds)
    head, apart = visibility_settled.split_kinds(kinds)
    fill = _filled(_FILL_ENTITY_COUNTS, ROWS=_every_kind_joined(_ENTITY_COUNT_ROWS_ONE, head))
    fill_apart = tuple(
        (part, _filled(_FILL_ENTITY_COUNTS, ROWS=_every_kind_joined(_ENTITY_COUNT_ROWS_ONE, kept)))
        for part, kept in apart.items()
    )
    by_kind = {one.kind: one for one in kinds}
    pairs = tuple((by_kind[a], by_kind[b]) for a, b in PAIRED)
    pair_rows = " UNION ALL ".join(_each_pair(_PAIR_COUNT_ROWS_ONE, pairs))
    fill_pairs = _filled(_FILL_PAIR_COUNTS, ROWS=pair_rows)
    recompute = _recompute_for(kinds, pairs, fill, fill_pairs, fill_apart)
    triggers = (
        *visibility_triggers.build(recompute, kinds),
        *visibility_panel.SHELVES_EMPTIED_FIRST,
    )
    version_13_triggers = tuple(
        visibility_triggers.build(replace(recompute, version_13=True), kinds)
    )
    loop = by_kind[_LOOP_KIND]
    loop_pairs = tuple(pair for pair in pairs if loop in pair)
    fill_loop_counts = (
        _filled(_DROP_KIND_COUNTS, KIND=loop.kind),
        _filled(_DROP_KIND_PAIRS, KIND=loop.kind),
        _filled(
            _filled(_FILL_ENTITY_COUNTS, ROWS=_every_kind_joined(_ENTITY_COUNT_ROWS_ONE, [loop])),
            SCOPE="",
        ),
        _filled(
            _filled(
                _FILL_PAIR_COUNTS,
                ROWS=" UNION ALL ".join(_each_pair(_PAIR_COUNT_ROWS_ONE, loop_pairs)),
            ),
            SCOPE="",
        ),
    )
    site = by_kind[_SITE_KIND]
    fill_site_counts = (
        _filled(_DROP_KIND_COUNTS, KIND=site.kind),
        _filled(
            _filled(_FILL_ENTITY_COUNTS, ROWS=_every_kind_joined(_ENTITY_COUNT_ROWS_ONE, [site])),
            SCOPE="",
        ),
    )
    return _Built(
        recompute=recompute,
        fill_every_entity_count=_filled(_filled(_FILL_ENTITY_COUNTS, ROWS=rows), SCOPE=""),
        entity_count_differences=_filled(_ENTITY_COUNT_DIFFERENCES, ROWS=_filled(rows, SCOPE="")),
        fill_every_pair_count=_filled(fill_pairs, SCOPE=""),
        pair_count_differences=_filled(_PAIR_COUNT_DIFFERENCES, ROWS=_filled(pair_rows, SCOPE="")),
        fill_loop_counts=fill_loop_counts,
        fill_site_counts=fill_site_counts,
        triggers=triggers,
        version_13_triggers=version_13_triggers,
        drop_triggers=tuple(
            _filled("DROP TRIGGER IF EXISTS <<NAME>>", NAME=name)
            for name in (*(name for name, _table, _ddl in triggers), *RETIRED_TRIGGERS)
        ),
    )


def triggers() -> tuple[tuple[str, str, str], ...]:
    return _built().triggers


def triggered_tables() -> frozenset[str]:
    return frozenset(table for _name, table, _ddl in triggers())


RETIRED_TRIGGERS = (
    "vis_folders_name_before",
    "vis_recompute_fold_before",
    "vis_recompute_fold_answers_things",
    "vis_recompute_take",
    "vis_recompute_give",
    "vis_stats_insert",
    "vis_stats_delete",
    "vis_stats_update",
    "vis_accounts_platform",
    "vis_platforms_parent",
    "vis_acl_grants_insert_platform",
    "vis_acl_grants_delete_platform",
    "vis_acl_grants_update_platform",
    "vis_platform_user_state_insert",
    "vis_platform_user_state_delete",
    "vis_platform_user_state_update",
    "vis_accounts_site",
    "vis_accounts_site_before",
    "vis_accounts_delete_before",
    "vis_asset_accounts_insert",
    "vis_asset_accounts_insert_before",
    "vis_asset_accounts_delete",
    "vis_asset_accounts_delete_before",
    "vis_asset_accounts_update",
    "vis_asset_accounts_update_before",
    *(
        f"vis_{table}_{verb}{half}"
        for table in ("asset_tags", "asset_people", "collection_items")
        for verb in ("insert", "delete", "update")
        for half in ("_plain", "")
    ),
)

_FILL_EVERY_PLACE = _filled(_PLACE_ROWS, PLACES=_EVERY_USER_EVERY_PLACE)

_FILL_ROWS = _filled(_INSERT_ROWS, ROWS=_filled(_VERDICT_ROWS, PAIRS=_EVERY_USER_EVERY_FILE))


def _body_of(ddl: str) -> str:
    # quirk: SQLite keeps the text of a CREATE without its IF NOT EXISTS
    return " ".join(re.split(r"\s(?:BEFORE|AFTER|INSTEAD OF)\s", ddl, maxsplit=1)[1].split())


@functools.cache
def _due_views() -> tuple[tuple[str, str], ...]:
    kinds = counted()
    by_kind = {one.kind: one for one in kinds}
    pairs = [(by_kind[a], by_kind[b]) for a, b in PAIRED]
    own = visibility_settled._own(kinds, pairs)
    return tuple(visibility_due.views(kinds, pairs, own))


async def _drop_triggers(connection: Connection) -> None:
    for statement in _built().drop_triggers:
        await connection.execute(statement)


async def _create_triggers(connection: Connection) -> None:
    await connection.execute(visibility_refill.CREATE)
    await connection.execute(visibility_owing.CREATE)
    await _add_columns(connection, "visibility_owing", visibility_owing.COLUMNS)
    for table in visibility_sums.TABLES:
        await connection.execute(table)
    await connection.execute(visibility_deferred.CREATE_FILING)
    await _add_columns(connection, "visibility_filing", visibility_deferred.COLUMNS)
    await connection.execute(viewer_leftover.CREATE)
    for table in visibility_arrivals.TABLES:
        await connection.execute(table)
    await connection.execute(visibility_settled.CREATE_UNDECIDED)
    await connection.execute(visibility_settled.CREATE_READ)
    await connection.execute(visibility_hiding.CREATE)
    await visibility_moving.create(connection)
    await visibility_settled.create_step_views(connection, _built().triggers)
    for _name, _table, ddl in _built().triggers:
        await connection.execute(ddl)
    await visibility_due.write_views(connection, _due_views())
    await _drop_retired_step_views(connection)
    await visibility_made.record(connection)


async def _drop_retired_step_views(connection: Connection) -> None:
    steps = frozenset(table for _name, table, _ddl in _built().triggers)
    await visibility_due.drop_views_but(connection, visibility_settled.RECOMPUTE, steps)


async def refresh_everything(connection: Connection) -> None:
    await _drop_triggers(connection)
    await connection.execute(visibility_walls.CREATE)
    await visibility_settled.start_empty(connection)
    await connection.execute(visibility_refill.CREATE)
    await connection.execute(visibility_refill.CLEAR)
    await visibility_by_media.make_whole(connection)
    await connection.execute(_CLEAR_ANCESTRY)
    await connection.execute(_FILL_ANCESTRY)
    await connection.execute(_CLEAR_PENDING)
    await connection.execute(_CLEAR_ROWS)
    await connection.execute(_CLEAR_PLACES)
    await connection.execute(_FILL_EVERY_PLACE)
    await connection.execute(_FILL_ROWS)
    await connection.execute(_CLEAR_PLACES)
    await connection.execute(_CLEAR_STATS)
    await connection.execute(_FILL_STATS)
    await connection.execute(_CLEAR_ENTITY_COUNTS)
    await connection.execute(_built().fill_every_entity_count)
    await connection.execute(visibility_newest.filled())
    await visibility_walls.fill(connection)
    await connection.execute(_CLEAR_PAIR_COUNTS)
    await connection.execute(_built().fill_every_pair_count)
    await connection.execute(_CLEAR_PARTNER_COUNTS)
    await connection.execute(_FILL_PARTNER_COUNTS)
    await _create_triggers(connection)


_EXPECTED_ROWS = _filled(
    "INSERT INTO visibility_expected (user_id, asset_id, concealed) <<ROWS>>",
    ROWS=_filled(_VERDICT_ROWS, PAIRS=_EVERY_USER_EVERY_FILE),
)


Difference = tuple[str, str, str | None, int | None]


async def _compared(connection: Connection, statements: Sequence[str]) -> list[Difference]:
    found: list[Difference] = []
    for statement in (*_EMPTY_EXPECTED_ROWS, _CLEAR_PLACES, _FILL_EVERY_PLACE):
        await connection.execute(statement)
    try:
        await connection.execute(_EXPECTED_ROWS)
    finally:
        await connection.execute(_CLEAR_PLACES)
    try:
        for statement in statements:
            rows = await connection.execute_fetchall(statement)
            found.extend(
                (str(row[0]), str(row[1]), None if row[2] is None else str(row[2]), row[3])
                for row in rows
            )
    finally:
        await connection.execute(_EMPTY_EXPECTED_ROWS[-1])
    return found


async def row_differences(connection: Connection) -> list[Difference]:
    return await _compared(connection, (_DIFFERENCES,))


async def differences(connection: Connection) -> list[Difference]:
    return await _compared(
        connection,
        (
            _ANCESTRY_DIFFERENCES,
            _DIFFERENCES,
            _STATS_DIFFERENCES,
            _built().entity_count_differences,
            _built().pair_count_differences,
            _PARTNER_COUNT_DIFFERENCES,
            visibility_walls.DIFFERENCES,
            visibility_newest.DIFFERENCES,
        ),
    )


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        for statement in _CREATED:
            await connection.execute(statement)
        await _create_pair_counts(connection)
        await refresh_everything(connection)
        log.info("visibility.backfilled")
    for since, before, step in _steps():
        if since <= on_disk < before:
            await step(connection, on_disk)


_CREATED = (
    _CREATE_FOLDER_ANCESTRY,
    _CREATE_ANCESTRY_INDEX,
    _CREATE_VIEWER_ASSETS,
    _CREATE_CONCEALED_INDEX,
    _CREATE_VIEWER_STATS,
    _CREATE_ENTITY_COUNTS,
    *visibility_newest.CREATE_INDEXES,
    _CREATE_PENDING,
    _CREATE_PLACES,
)

_Step = Callable[[Connection, int], Awaitable[None]]


def _alone(step: Callable[[Connection], Awaitable[None]]) -> _Step:
    async def run(connection: Connection, _on_disk: int) -> None:
        await step(connection)

    return run


async def _rebuilt(connection: Connection, on_disk: int) -> None:
    await refresh_everything(connection)
    log.info("visibility.songs_counted" if on_disk == 11 else "visibility.songs_hidden_and_shared")


async def _timed_columns(connection: Connection, _on_disk: int) -> None:
    await _add_columns(connection, "viewer_entity_counts", ("permitted_ms", "concealed_ms"))


def _steps() -> tuple[tuple[int, int, _Step], ...]:
    by = visibility_by_media
    return (
        (1, 21, _alone(by.mark_unfilled)),
        (1, 23, _alone(functools.partial(by.mark_unfilled, fill=by.BY_FILE))),
        (1, 25, _alone(functools.partial(by.mark_unfilled, fill=by.BY_THING))),
        (1, 31, _alone(functools.partial(by.mark_unfilled, fill=by.BY_MEASURE))),
        (1, 34, _alone(functools.partial(by.mark_unfilled, fill=by.BY_COLUMN))),
        *(
            (1, 40, _alone(functools.partial(by.mark_unfilled, fill=one)))
            for one in by.BY_LINK_FILLS
        ),
        (1, 41, _alone(functools.partial(by.mark_unfilled, fill=by.BY_ENRICHED))),
        (1, 40, _alone(visibility_newest.add_columns)),
        (1, 15, _timed_columns),
        (1, 11, _alone(_size_the_counts)),
        (11, 13, _rebuilt),
        (13, 14, _alone(share_the_steps)),
        (13, 15, _alone(time_the_counts)),
        (15, 16, _alone(visibility_panel.count_the_panel)),
        (1, 20, visibility_settled.later_steps),
        (1, 22, _alone(count_the_views)),
        (1, 23, _alone(count_by_file)),
        (1, 25, _alone(count_by_thing)),
        (1, 27, _alone(withdraw_large_narrowings)),
        (1, 28, _alone(refill_by_user)),
        (1, 29, _alone(count_files_under_folders)),
        (1, 32, _alone(decide_a_filing_once)),
        (32, 33, _alone(list_read_files_once)),
        (1, 34, _alone(count_the_columns)),
        (34, 35, _alone(owe_large_moves)),
        (35, 36, _alone(fold_on_the_key)),
        (36, 37, _alone(record_quiet_moves)),
        (37, 38, _alone(record_told_moves)),
        (38, 39, _alone(refill_who_lost_many)),
        (1, 40, _alone(keep_the_newest)),
        (40, 41, _alone(owe_large_losses)),
        (41, 42, _alone(leave_what_is_taken)),
        (1, 43, _alone(read_what_is_still_theirs)),
        (42, 44, _alone(hide_without_staging)),
        (31, 45, _alone(band_sizes_in_thousands)),
        (45, 46, _alone(record_what_arrives)),
        (46, 47, _alone(number_the_moves)),
        (47, 48, _alone(page_large_hides)),
        (48, 49, _alone(read_only_what_a_thing_going_is_under)),
        (49, 50, _alone(page_large_narrowings)),
        (50, 51, _alone(lead_with_the_folders_above)),
        (51, 52, _alone(add_up_large_losses)),
        (1, 53, _alone(keep_the_total_whole)),
        (53, 54, _alone(pass_over_copies_nobody_has)),
        (54, 55, _alone(list_no_file_for_a_show)),
        (55, 56, _alone(call_what_every_hide_does)),
    )


async def call_what_every_hide_does(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.hides_called")


async def list_no_file_for_a_show(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.shows_list_nothing")


async def pass_over_copies_nobody_has(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.copies_passed_over")


async def keep_the_total_whole(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    for statement in visibility_owing.NEVER_OWED:
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(statement)
    log.info("visibility.total_kept_whole")


async def page_large_narrowings(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.narrowings_paged")


async def add_up_large_losses(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.losses_added_up")


async def lead_with_the_folders_above(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.places_led_by_folders")


async def read_only_what_a_thing_going_is_under(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.going_reads_its_own")


async def page_large_hides(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.hides_paged")


async def number_the_moves(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.moves_numbered")


async def record_what_arrives(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.arrivals_recorded")


async def band_sizes_in_thousands(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    for statement in visibility_by_media.MEASURES_STARTED_OVER:
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(statement)
    await visibility_due.write_views(connection, _due_views())
    log.info("visibility.sizes_in_thousands")


async def hide_without_staging(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.hides_unstaged")


async def read_what_is_still_theirs(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    await visibility_due.write_views(connection, _due_views())
    log.info("visibility.owed_read_from_their_files")


async def leave_what_is_taken(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.taken_files_left")


async def owe_large_losses(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.large_losses_owed")


async def keep_the_newest(connection: Connection) -> None:
    await _drop_triggers(connection)
    await visibility_newest.mark_to_find(connection)
    await _create_triggers(connection)
    log.info("visibility.newest_kept")


async def refill_who_lost_many(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.lost_files_refilled")


async def record_told_moves(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.told_moves_recorded")


async def record_quiet_moves(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.quiet_moves_recorded")


async def fold_on_the_key(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.fold_on_the_key")


async def owe_large_moves(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.large_moves_owed")


async def count_the_columns(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    await visibility_by_media.restart_columns(connection)
    log.info("visibility.columns_kept")


async def decide_a_filing_once(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.filings_decided_once")


async def list_read_files_once(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.read_files_listed_once")


async def count_files_under_folders(connection: Connection) -> None:
    folder = next(one for one in counted() if one.kind == _FOLDER_KIND)
    fill = _one_user_kind_fill(folder)
    await _drop_triggers(connection)
    for row in await connection.execute_fetchall(_EVERY_USER):
        began = time.monotonic()
        await connection.execute(_DROP_ONE_USER_KIND, (row[0], _FOLDER_KIND))
        await connection.execute(fill, (row[0],))
        await connection.execute(visibility_newest.filled("?"), (row[0],))
        log.info(
            "visibility.folders_counted_for_user",
            user_id=row[0],
            ms=round((time.monotonic() - began) * 1000),
        )
    await visibility_walls.fill(connection)
    await _create_triggers(connection)
    log.info("visibility.folders_counted_by_file")


async def refill_by_user(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.refilled_by_user")


async def withdraw_large_narrowings(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.narrowings_withdrawn")


async def count_by_thing(connection: Connection) -> None:
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.by_thing_kept")


async def count_by_file(connection: Connection) -> None:
    by_kind = {one.kind: one for one in counted()}
    viewed = [by_kind[kind] for kind in visibility_by_viewed.VIEWED_FILE_KINDS]
    rows = _every_kind_joined(_ENTITY_COUNT_ROWS_ONE, viewed)
    await _drop_triggers(connection)
    for one in viewed:
        await connection.execute(_filled(_DROP_KIND_COUNTS, KIND=one.kind))
    await connection.execute(_filled(_filled(_FILL_ENTITY_COUNTS, ROWS=rows), SCOPE=""))
    await visibility_walls.fill(connection)
    await _create_triggers(connection)
    log.info("visibility.by_file_kept")


async def count_the_views(connection: Connection) -> None:
    by_kind = {one.kind: one for one in counted()}
    viewed = [by_kind[kind] for kind in visibility_by_viewed.VIEWED_KINDS]
    rows = _every_kind_joined(_ENTITY_COUNT_ROWS_ONE, viewed)
    await _drop_triggers(connection)
    for one in viewed:
        await connection.execute(_filled(_DROP_KIND_COUNTS, KIND=one.kind))
    await connection.execute(_filled(_filled(_FILL_ENTITY_COUNTS, ROWS=rows), SCOPE=""))
    await visibility_walls.fill(connection)
    await _create_triggers(connection)
    log.info("visibility.views_counted")


async def _size_the_counts(connection: Connection) -> None:
    for table in ("viewer_stats", "viewer_entity_counts"):
        await _add_columns(connection, table, ("permitted_bytes", "concealed_bytes"))
    await refresh_everything(connection)
    log.info("visibility.sized")


async def _add_columns(connection: Connection, table: str, columns: Sequence[str]) -> None:
    for column in columns:
        if not await column_exists(connection, table, column):
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(_ADD_COLUMN.format(table=table, column=column))


async def time_the_counts(connection: Connection) -> None:
    await _drop_triggers(connection)
    await connection.execute(_CLEAR_ENTITY_COUNTS)
    await connection.execute(_built().fill_every_entity_count)
    await connection.execute(visibility_newest.filled())
    await _create_triggers(connection)
    log.info("visibility.timed")


async def share_the_steps(connection: Connection) -> None:
    rows = await connection.execute_fetchall(_TRIGGERS_PRESENT)
    present = {str(row[0]): _body_of(str(row[1])) for row in rows}
    shared = {name: _body_of(ddl) for name, _table, ddl in _built().triggers}
    if present == shared:
        log.info("visibility.steps_shared", triggers=len(shared), rewritten=0)
        return
    written = {name: _body_of(ddl) for name, _table, ddl in _built().version_13_triggers}
    if present != written:
        await refresh_everything(connection)
        log.warning("visibility.steps_shared_by_a_rebuild", triggers=len(shared))
        return
    await _drop_triggers(connection)
    await _create_triggers(connection)
    log.info("visibility.steps_shared", triggers=len(shared), rewritten=len(written))


async def _create_pair_counts(connection: Connection) -> None:
    await connection.execute(_CREATE_PAIR_COUNTS)
    await connection.execute(_CREATE_PAIR_COUNTS_B_INDEX)
    await connection.execute(_CREATE_PAIR_COUNTS_EMPTY_INDEX)
    await connection.execute(_CREATE_PARTNER_COUNTS)


async def _every_way_declared(connection: Connection) -> None:
    for table in SLICE_TABLES:
        if table not in WAYS and await column_exists(connection, table, "asset_id"):
            raise DatabaseError(
                f"{table!r} is in this library and no slice declared it before the library opened"
                " (register_enriched): the files it enriched would not be counted"
            )


async def keep_true(connection: Connection) -> None:
    await _every_way_declared(connection)
    await visibility_arrivals.ask_again(connection)
    rows = await connection.execute_fetchall(_TRIGGERS_PRESENT)
    present = {str(row[0]): _body_of(str(row[1])) for row in rows}
    wanted = {name: _body_of(ddl) for name, _table, ddl in _built().triggers}
    missing = [name for name, body in wanted.items() if present.get(name) != body]
    stale = sorted(name for name in present if name not in wanted)
    unknown = [name for name in stale if name not in RETIRED_TRIGGERS]
    if missing or stale:
        log.warning("visibility.triggers_repaired", repaired=len(missing), stale=stale)
        if unknown:
            log.error("visibility.unknown_triggers", names=unknown)
        if not await visibility_made.by_a_build(connection):
            await refresh_everything(connection)
            return
        await visibility_made.drop(connection, stale)
        await _drop_triggers(connection)
        await _create_triggers(connection)
    await visibility_due.write_views(connection, _due_views())
    await _drop_retired_step_views(connection)
    out_of_step = await connection.execute_fetchall(_ANCESTRY_CHECK)
    if out_of_step:
        log.warning("visibility.ancestry_repaired")
        await refresh_everything(connection)
        return
    await visibility_hiding.finish_at_start(connection)
    if await visibility_settled.decide_once(connection):
        log.warning("visibility.undecided_settled")
    await visibility_settled.fold_what_is_owed(connection)


register_schema_initializer(
    COMPONENT,
    VERSION,
    initialize,
    depends_on=["identity", "library", "content", "user_state", "catalog", "access"],
    baseline=10,
)
register_schema_invariant(COMPONENT, keep_true)
after_boot(visibility_by_media.fill_in_background, visibility_by_media.fill_owed)
after_boot(visibility_by_media.check_columns, visibility_by_media.columns_whole)
after_boot(visibility_refill.remember, visibility_refill.holds_pages)
