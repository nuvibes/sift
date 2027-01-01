# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sift.kernel.access import (
    visibility_arrivals,
    visibility_by_viewed,
    visibility_deferred,
    visibility_hiding,
    visibility_moving,
    visibility_newest,
    visibility_owing,
    visibility_panel,
    visibility_refill,
    visibility_settled,
    visibility_sums,
    visibility_walls,
)
from sift.kernel.access.visibility_by_link import WAYS
from sift.kernel.access.visibility_copies import _FILE_STAYS, ROOT_GONE_WHEN, going
from sift.kernel.access.visibility_deferred import narrowing as _narrowing
from sift.kernel.access.visibility_deferred import widening as _widening
from sift.kernel.access.visibility_hide_steps import (
    _KIND_OF,
    _hidden_things,
    _many_of,
    _reach,
    hide_steps,
)
from sift.kernel.access.visibility_kinds import Counted
from sift.kernel.access.visibility_settled import RECOMPUTE
from sift.kernel.access.visibility_tables import (
    _CLEAR_PENDING,
    _EVERY_USER_FILES_OF_USERNAME,
    _EVERY_USER_ONE_FILE,
    _EVERY_USER_UNDER_FOLDER,
    _EVERY_USER_UNDER_SITE,
    _MEMBERS_OF,
    _MEMBERSHIP_TABLES,
    _ONE_USER_IN_ROOT,
    _ONE_USER_ONE_FILE,
    _ONE_USER_UNDER_FOLDER,
    _PAIR_ALIVE,
    _PAIR_SHOWN,
    _PARTNER_EMPTIED,
    _PARTNER_ENSURED,
    _PARTNER_MOVED,
    _SITE_KEYS,
    _STAGE_PAIRS,
    _USERNAME_KEYS,
    PLAIN_MEMBERSHIPS,
    Watched,
    _filled,
    plain,
)

if TYPE_CHECKING:
    from sift.kernel.access.visibility import _Recompute

_Named = list[tuple[str, str]]


def _partner_trigger(event: str, dp: str, ds: str, row: str) -> tuple[str, str]:
    name = "vis_pair_counts_" + event.split()[0].lower()
    body = [
        _filled(template, ROW=row, THIS=this, THAT=that, DP=dp, DS=ds)
        for this, that in (("a", "b"), ("b", "a"))
        for template in (_PARTNER_ENSURED, _PARTNER_MOVED, _PARTNER_EMPTIED)
    ]
    return name, _trigger(
        name, event, "viewer_pair_counts", body, when=dp + " != 0 OR " + ds + " != 0"
    )


def _partner_triggers() -> list[tuple[str, str]]:
    alive_new, shown_new = _filled(_PAIR_ALIVE, ROW="NEW"), _filled(_PAIR_SHOWN, ROW="NEW")
    alive_old, shown_old = _filled(_PAIR_ALIVE, ROW="OLD"), _filled(_PAIR_SHOWN, ROW="OLD")
    return [
        _partner_trigger("INSERT", alive_new, shown_new, "NEW"),
        _partner_trigger("DELETE", "-" + alive_old, "-" + shown_old, "OLD"),
        _partner_trigger(
            "UPDATE OF permitted, concealed",
            "(" + alive_new + " - " + alive_old + ")",
            "(" + shown_new + " - " + shown_old + ")",
            "NEW",
        ),
    ]


def _trigger(
    name: str,
    event: str,
    table: str,
    body: Sequence[str],
    *,
    when: str = "",
    timing: str = "AFTER",
) -> str:
    guard = (" WHEN " + when) if when else ""
    return (
        "CREATE TRIGGER IF NOT EXISTS "
        + name
        + " "
        + timing
        + " "
        + event
        + " ON "
        + table
        + guard
        + " BEGIN\n"
        + ";\n".join(body)
        + ";\nEND"
    )


def _not_already_held(table: str, keys: Sequence[Sequence[str]], *, updating: bool) -> str:
    if not keys:
        raise ValueError(f"{table!r} declares no keys to guard its triggers on")
    clauses: list[str] = []
    for key in keys:
        same = " AND ".join(column + " = NEW." + column for column in key)
        if updating:
            itself = " AND ".join(column + " = OLD." + column for column in key)
            same = same + " AND NOT (" + itself + ")"
        clauses.append(_filled(_NOT_HELD, TABLE=table, SAME=same))
    return " AND ".join(clauses)


_NOT_HELD = "NOT EXISTS (SELECT 1 FROM <<TABLE>> WHERE <<SAME>>)"

_GRANT_READ = ("object_type", "object_id", "subject_user_id", "effect")


def _changed(columns: Sequence[str]) -> str:
    return " OR ".join("OLD." + column + " IS NOT NEW." + column for column in columns)


def _update_columns(event: str) -> list[str] | None:
    head = "UPDATE OF "
    if not event.startswith(head):
        return None
    return [column.strip() for column in event[len(head) :].split(",")]


def _watching(kinds: Sequence[Counted]) -> dict[str, Watched]:
    merged: dict[str, Watched] = {}
    for one in (on for kind in kinds for on in kind.watched()):
        held = merged.get(one.table)
        if held is None:
            merged[one.table] = one
            continue
        mine, theirs = _update_columns(held.update), _update_columns(one.update)
        if mine is None or theirs is None:
            event = "UPDATE"
        else:
            event = "UPDATE OF " + ", ".join(dict.fromkeys([*mine, *theirs]))
        row = held.row if held.row == one.row else ""
        merged[one.table] = Watched(held.table, event, held.keys, row)
    return merged


def _pair(
    stem: str,
    event: str,
    table: str,
    before: Sequence[str],
    after: Sequence[str],
    when: str = "",
    after_when: str = "",
) -> _Named:
    return [
        (
            stem + "_before",
            _trigger(stem + "_before", event, table, before, when=when, timing="BEFORE"),
        ),
        (stem, _trigger(stem, event, table, after, when=after_when)),
    ]


def _folders(halves: _Recompute) -> _Named:
    return [_folder_arrives(), _folder_goes(halves), _folder_moves(halves)]


def _folder_arrives() -> tuple[str, str]:
    return (
        "vis_folders_insert",
        _trigger(
            "vis_folders_insert",
            "INSERT",
            "folders",
            [
                "INSERT INTO folder_ancestry (folder_id, ancestor_id, depth)"
                " SELECT NEW.id, NEW.id, 0"
                "  WHERE NEW.parent_id IS NULL"
                "     OR EXISTS (SELECT 1 FROM folders p"
                "                  JOIN folder_ancestry pa ON pa.folder_id = p.id"
                "                                        AND pa.ancestor_id = p.id"
                "                 WHERE p.id = NEW.parent_id AND p.root_id = NEW.root_id)",
                "INSERT INTO folder_ancestry (folder_id, ancestor_id, depth)"
                " SELECT NEW.id, pa.ancestor_id, pa.depth + 1"
                "   FROM folder_ancestry pa JOIN folders p ON p.id = pa.folder_id"
                "  WHERE p.id = NEW.parent_id AND p.root_id = NEW.root_id",
            ],
        ),
    )


def _folder_goes(halves: _Recompute) -> tuple[str, str]:
    return (
        "vis_folders_delete_before",
        _trigger(
            "vis_folders_delete_before",
            "DELETE",
            "folders",
            [
                *_finished(halves, visibility_moving.FOLDER),
                _CLEAR_PENDING,
                _filled(_STAGE_PAIRS, PAIRS=_EVERY_USER_UNDER_FOLDER.format(folder="OLD.id")),
                *halves.take(),
                _CLEAR_PENDING,
            ],
            timing="BEFORE",
        ),
    )


def _folder_moves(halves: _Recompute) -> tuple[str, str]:
    return (
        "vis_folders_move",
        _trigger(
            "vis_folders_move",
            "UPDATE OF parent_id, root_id",
            "folders",
            when=_changed(["parent_id", "root_id"]),
            body=[
                *_moving(
                    halves,
                    halves.split(_EVERY_USER_UNDER_FOLDER.format(folder="NEW.id"))[0],
                    visibility_moving.FOLDER,
                ),
                "DELETE FROM folder_ancestry"
                " WHERE folder_id IN (SELECT folder_id FROM folder_ancestry"
                "                      WHERE ancestor_id = NEW.id)"
                "   AND NOT (NEW.parent_id IS NULL"
                "            OR (EXISTS (SELECT 1 FROM folders p"
                "                          JOIN folder_ancestry pa ON pa.folder_id = p.id"
                "                                                AND pa.ancestor_id = p.id"
                "                         WHERE p.id = NEW.parent_id AND p.root_id = NEW.root_id)"
                "                AND NOT EXISTS (SELECT 1 FROM folder_ancestry s"
                "                                 WHERE s.ancestor_id = NEW.id"
                "                                   AND s.folder_id = NEW.parent_id)))",
                "DELETE FROM folder_ancestry"
                " WHERE folder_id IN (SELECT folder_id FROM folder_ancestry"
                "                      WHERE ancestor_id = NEW.id)"
                "   AND ancestor_id NOT IN (SELECT folder_id FROM folder_ancestry"
                "                            WHERE ancestor_id = NEW.id)",
                "INSERT INTO folder_ancestry (folder_id, ancestor_id, depth)"
                " SELECT s.folder_id, pa.ancestor_id, s.depth + 1 + pa.depth"
                "   FROM folder_ancestry s, folder_ancestry pa"
                "  WHERE s.ancestor_id = NEW.id"
                "    AND pa.folder_id = NEW.parent_id"
                "    AND EXISTS (SELECT 1 FROM folders p"
                "                 WHERE p.id = NEW.parent_id AND p.root_id = NEW.root_id)",
                *halves.give(),
            ],
        ),
    )


def _file_going(halves: _Recompute) -> _Named:
    return [
        (
            "vis_assets_delete_before",
            _trigger(
                "vis_assets_delete_before",
                "DELETE",
                "assets",
                halves.going(_EVERY_USER_ONE_FILE.format(asset="OLD.id")),
                timing="BEFORE",
            ),
        ),
        *([] if halves.version_13 else [_file_timed()]),
    ]


def _file_timed() -> tuple[str, str]:
    name = "vis_assets_added"
    body = [visibility_newest.RETIMED]
    return (
        name,
        _trigger(name, "UPDATE OF added_at", "assets", body, when=_changed(["added_at"])),
    )


def _memberships(halves: _Recompute, by_table: dict[str, Watched]) -> _Named:
    # quirk: SQLite fires a BEFORE trigger for a row it then ignores as a duplicate
    unwatched = sorted(set(_MEMBERSHIP_TABLES) - set(by_table))
    if unwatched:  # pragma: no cover
        raise RuntimeError(f"membership tables {unwatched} are not counted, so carry no keys")
    made: _Named = []
    new = _EVERY_USER_ONE_FILE.format(asset="NEW.asset_id")
    old = _EVERY_USER_ONE_FILE.format(asset="OLD.asset_id")
    for table, one in by_table.items():
        events = (
            ("insert", "INSERT", new, ("NEW",), _not_already_held(table, one.keys, updating=False)),
            ("delete", "DELETE", old, ("OLD",), "" if halves.version_13 else going(table)[0]),
            (
                "update",
                one.update,
                old + " UNION ALL " + new,
                ("OLD", "NEW"),
                _not_already_held(table, one.keys, updating=True),
            ),
        )
        for verb, event, pairs, rows, held in events:
            if one.row:
                either = " OR ".join(_filled(one.row, ROW=row) for row in rows)
                held = " AND ".join(guard for guard in (held, f"({either})") if guard)
            stem = "vis_" + table + "_" + verb
            if halves.version_13 or table not in PLAIN_MEMBERSHIPS:
                made += _pair(
                    stem,
                    event,
                    table,
                    *halves.split(pairs, table=table),
                    when=held,
                    after_when=going(table)[1]
                    if verb == "delete" and not halves.version_13
                    else "",
                )
                continue
            made.append(_filed_once(halves, stem + "_before", event, table, pairs, rows, held))
    if not halves.version_13:
        name = "vis_asset_locations_root_gone"
        body = [visibility_settled.undecided("OLD.asset_id", "1")]
        ddl = _trigger(
            name, "DELETE", "asset_locations", body, when=ROOT_GONE_WHEN, timing="BEFORE"
        )
        made.append((name, ddl))
    return made


def _filed_once(
    halves: _Recompute,
    name: str,
    event: str,
    table: str,
    pairs: str,
    rows: tuple[str, ...],
    held: str,
) -> tuple[str, str]:
    alone = "(" + " AND ".join(plain(table, row) for row in rows) + ")"
    before, _after = halves.split(pairs, table=table, plain=True)
    recorded = [visibility_settled.undecided(row + ".asset_id", "NOT " + alone) for row in rows]
    body = [*before, *recorded]
    return (name, _trigger(name, event, table, body, when=held, timing="BEFORE"))


def _sites(halves: _Recompute) -> _Named:
    # quirk: SQLite shows a trigger fired by a cascade the parent row as already gone
    username = halves.split(_EVERY_USER_FILES_OF_USERNAME.format(username="NEW.id"))
    site = halves.split(_EVERY_USER_UNDER_SITE.format(site="NEW.id"))
    return [
        *_pair(
            "vis_usernames_site",
            "UPDATE OF site_id",
            "usernames",
            _moving(halves, username[0], visibility_moving.USERNAME),
            username[1],
            when=_changed(["site_id"])
            + " AND "
            + _not_already_held("usernames", _USERNAME_KEYS, updating=True),
        ),
        (
            "vis_usernames_delete_before",
            _trigger(
                "vis_usernames_delete_before",
                "DELETE",
                "usernames",
                [
                    _CLEAR_PENDING,
                    _filled(
                        _STAGE_PAIRS,
                        PAIRS=_EVERY_USER_FILES_OF_USERNAME.format(username="OLD.id"),
                    ),
                    *halves.take(),
                    _CLEAR_PENDING,
                ],
                timing="BEFORE",
            ),
        ),
        *_pair(
            "vis_sites_parent",
            "UPDATE OF parent_id",
            "sites",
            _moving(halves, site[0], visibility_moving.SITE),
            site[1],
            when=_changed(["parent_id"])
            + " AND "
            + _not_already_held("sites", _SITE_KEYS, updating=True),
        ),
        (
            "vis_sites_delete_before",
            _trigger(
                "vis_sites_delete_before",
                "DELETE",
                "sites",
                [
                    *_finished(halves, visibility_moving.SITE),
                    _CLEAR_PENDING,
                    _filled(_STAGE_PAIRS, PAIRS=_EVERY_USER_UNDER_SITE.format(site="OLD.id")),
                    *halves.take(),
                    _CLEAR_PENDING,
                ],
                timing="BEFORE",
            ),
        ),
    ]


def _finished(halves: _Recompute, kind: str) -> list[str]:
    return [] if halves.version_13 else list(visibility_moving.finish_before_it_goes(kind))


def _moving(halves: _Recompute, before: list[str], kind: str) -> list[str]:
    if halves.version_13:
        return before
    clear, stage, *take = before
    unless = " WHERE NOT " + visibility_moving.recorded(kind)
    return [visibility_moving.call(kind), clear, stage + unless, *take]


_EVERY_USER_FILES_OF_PERSON = (
    "SELECT DISTINCT u.id AS user_id, ap.asset_id FROM users u, asset_people ap"
    " WHERE ap.person_id = {person}"
)
_PERSON_KEYS: tuple[tuple[str, ...], ...] = (("id",),)


def _people(halves: _Recompute) -> _Named:
    before, after = halves.split(_EVERY_USER_FILES_OF_PERSON.format(person="NEW.id"))
    return [
        *_pair(
            "vis_people_country",
            "UPDATE OF country",
            "people",
            _moving(halves, before, visibility_moving.PERSON),
            after,
            when=_changed(["country"])
            + " AND "
            + _not_already_held("people", _PERSON_KEYS, updating=True),
        ),
        (
            "vis_people_delete_before",
            _trigger(
                "vis_people_delete_before",
                "DELETE",
                "people",
                [
                    _CLEAR_PENDING,
                    _filled(
                        _STAGE_PAIRS, PAIRS=_EVERY_USER_FILES_OF_PERSON.format(person="OLD.id")
                    ),
                    *halves.take(),
                    _CLEAR_PENDING,
                ],
                timing="BEFORE",
            ),
        ),
    ]


def _photo_sets() -> _Named:
    from sift.kernel.access.visibility_by_media import SET_NAME_STALED

    return [
        (
            "vis_photo_sets_name",
            _trigger(
                "vis_photo_sets_name",
                "UPDATE OF name",
                "photo_sets",
                [SET_NAME_STALED],
                when=_changed(["name"]),
            ),
        ),
        (
            "vis_photo_sets_delete_before",
            _trigger(
                "vis_photo_sets_delete_before",
                "DELETE",
                "photo_sets",
                [SET_NAME_STALED],
                when="EXISTS (SELECT 1 FROM photo_set_items WHERE photo_set_id = OLD.id)",
                timing="BEFORE",
            ),
        ),
    ]


def _enriched_words() -> _Named:
    from sift.kernel.access.visibility_by_media import ENRICHED_STALED

    made: _Named = []
    for table in sorted(WAYS):
        named = WAYS[table].named_by
        if named is None:
            continue
        on, column = named.table, named.column
        used = "EXISTS (SELECT 1 FROM " + table + " WHERE " + named.used + ")"  # noqa: S608
        for name, event, row, when, timing in (
            (column, "UPDATE OF " + column, "NEW", _changed([column]) + " AND ", "AFTER"),
            ("delete_before", "DELETE", "OLD", "", "BEFORE"),
        ):
            name = "vis_" + on + "_" + name
            when += _filled(used, ROW=row)
            ddl = _trigger(name, event, on, [ENRICHED_STALED], when=when, timing=timing)
            made.append((name, ddl))
    return made


_ONE_USER_EVERY_FILE_OF = "SELECT {user} AS user_id, a.id AS asset_id FROM assets a"
_ONE_USER_ROWS = "SELECT user_id, asset_id FROM viewer_assets WHERE user_id = {user}"


def _grants(halves: _Recompute) -> _Named:
    made: _Named = []
    grant_events = [("INSERT", "NEW", ""), ("DELETE", "OLD", ""), ("UPDATE", "NEW", "")]
    if not halves.version_13:
        grant_events.append(("UPDATE", "OLD", "_was"))
    for event, row, tail in grant_events:
        user = row + ".subject_user_id"
        obj = row + ".object_id"
        owing = functools.partial(
            halves.owing,
            row=row,
            widening=_widening(event, tail),
            narrowing=_narrowing(event, tail),
        )
        kinds: dict[str, Sequence[str]] = {
            visibility_deferred.GLOBAL: (
                halves.user(user)
                if halves.version_13
                else owing(
                    _ONE_USER_EVERY_FILE_OF.format(user=user),
                    withdrawn=_ONE_USER_ROWS.format(user=user),
                )
            ),
            "root": owing(_ONE_USER_IN_ROOT.format(user=user, root=obj)),
            "folder": owing(_ONE_USER_UNDER_FOLDER.format(user=user, folder=obj)),
            "item": halves.owing(_ONE_USER_ONE_FILE.format(user=user, asset=obj)),
        }
        for kind, members in _MEMBERS_OF.items():
            kinds[kind] = owing(members.format(user=user, object=obj))
        for kind, body in kinds.items():
            name = "vis_acl_grants_" + event.lower() + "_" + kind + tail
            when = row + ".object_type = '" + kind + "'"
            if event == "UPDATE" and not halves.version_13:
                when = when + " AND (" + _changed(_GRANT_READ) + ")"
            made.append((name, _trigger(name, event, "acl_grants", body, when=when)))
    return made


def _hiding(halves: _Recompute, viewed: Watched) -> _Named:
    made: _Named = []
    if not halves.version_13:
        made += _viewing(halves, viewed)
    hiding: list[tuple[str, str, str]] = [
        ("asset_user_state", "asset_id", _ONE_USER_ONE_FILE.replace("{asset}", "{object}")),
        *_hidden_things(),
    ]
    for table, column, members in hiding:
        if not halves.version_13 and table == viewed.table:
            continue
        if halves.version_13:
            made += _hiding_in_place(halves, table, column, members)
            continue
        made += _hiding_large(halves, table, column, members)
    return made


def _hiding_in_place(halves: _Recompute, table: str, column: str, members: str) -> _Named:
    made: _Named = []
    for event, row in (("INSERT", "NEW"), ("DELETE", "OLD")):
        name = "vis_" + table + "_" + event.lower()
        body = halves.whole(members.format(user=row + ".user_id", object=row + "." + column))
        made.append((name, _trigger(name, event, table, body)))
    name = "vis_" + table + "_update"
    reached = members.format(user="NEW.user_id", object="NEW." + column)
    made.append((name, _trigger(name, "UPDATE OF hidden", table, halves.whole(reached))))
    return made


_FILED_SHOWN = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id)"
    " SELECT <<ROW>>.user_id, '<<KIND>>', <<ROW>>.<<COLUMN>> WHERE <<WHEN>>"
    " ON CONFLICT DO UPDATE SET after = ''"
)

_UNLESS = "<<PAIRS>> LIMIT (<<WHEN>>) - 1"


def _hiding_large(halves: _Recompute, table: str, column: str, members: str) -> _Named:
    kind = _KIND_OF[table]

    def reach(row: str) -> str:
        return _reach(members, row, column)

    def many(row: str) -> str:
        return _many_of(kind, column, members, row)

    def over(row: str, when: str) -> str:
        return visibility_hiding.over(row, kind, column, when)

    def show(row: str, when: str) -> str:
        return _filled(_FILED_SHOWN, ROW=row, KIND=kind, COLUMN=column, WHEN=when)

    def few(pairs: str, unless: str) -> list[str]:
        return halves.whole(_filled(_UNLESS, PAIRS=pairs, WHEN=unless))

    hiding = "NEW.hidden = 1 AND " + many("NEW")
    showing = "OLD.hidden = 1 AND " + many("OLD")
    same = "OLD.user_id = NEW.user_id AND OLD." + column + " = NEW." + column
    read = ("hidden", "user_id", column)
    update = [
        *few(reach("OLD") + " UNION ALL " + reach("NEW"), f"{same} AND {many('NEW')}"),
        show("NEW", f"{same} AND OLD.hidden = 1 AND {many('NEW')}"),
        over("OLD", f"NOT ({same} AND {hiding})"),
        visibility_hiding.run("NEW", kind, column),
    ]
    named = [
        (
            "insert",
            "INSERT",
            [
                *few(reach("NEW"), hiding),
                over("NEW", f"NOT ({hiding})"),
                visibility_hiding.run("NEW", kind, column),
            ],
            "",
        ),
        (
            "delete",
            "DELETE",
            [*few(reach("OLD"), showing), show("OLD", showing), over("OLD", "1")],
            "",
        ),
        ("update", "UPDATE OF " + ", ".join(read), update, _changed(read)),
    ]
    return [
        (
            "vis_" + table + "_" + verb,
            _trigger("vis_" + table + "_" + verb, event, table, body, when=when),
        )
        for verb, event, body, when in named
    ]


def _viewing(halves: _Recompute, viewed: Watched) -> _Named:
    table = viewed.table
    read = ("hidden", "user_id", "asset_id")
    was_viewed = "(OLD." + visibility_by_viewed.VIEWED_AT + " IS NULL)"
    now_viewed = "(NEW." + visibility_by_viewed.VIEWED_AT + " IS NULL)"
    moved_key = _changed(("user_id", "asset_id"))
    moved = (
        "("
        + _changed(("hidden",))
        + " OR "
        + was_viewed
        + " IS NOT "
        + now_viewed
        + " OR (("
        + moved_key
        + ") AND ("
        + counted_state("OLD")
        + " OR "
        + counted_state("NEW")
        + ")))"
    )
    both = (
        _EVERY_USER_ONE_FILE.format(asset="OLD.asset_id")
        + " UNION ALL "
        + _EVERY_USER_ONE_FILE.format(asset="NEW.asset_id")
    )
    update = "UPDATE OF " + ", ".join((*read, visibility_by_viewed.VIEWED_AT))
    return [
        *_pair(
            "vis_" + table + "_insert",
            "INSERT",
            table,
            *halves.split(_EVERY_USER_ONE_FILE.format(asset="NEW.asset_id"), table=table),
            when=viewed_state("NEW")
            + " AND "
            + _not_already_held(table, viewed.keys, updating=False),
        ),
        *_pair(
            "vis_" + table + "_delete",
            "DELETE",
            table,
            *halves.split(_EVERY_USER_ONE_FILE.format(asset="OLD.asset_id"), table=table),
            when=viewed_state("OLD") + " AND " + _FILE_STAYS,
            after_when=_FILE_STAYS,
        ),
        *_pair(
            "vis_" + table + "_update",
            update,
            table,
            *halves.split(both, table=table),
            when=moved
            + " AND NOT "
            + _hidden_alone()
            + " AND "
            + _not_already_held(table, viewed.keys, updating=True),
        ),
        _hidden(
            halves,
            table,
            "insert",
            "INSERT",
            "NEW",
            "NEW.hidden = 1 AND NOT " + viewed_state("NEW"),
        ),
        _hidden(
            halves,
            table,
            "delete",
            "DELETE",
            "OLD",
            "OLD.hidden = 1 AND NOT " + viewed_state("OLD") + " AND " + _FILE_STAYS,
        ),
        _hidden(halves, table, "update", update, "NEW", _hidden_alone()),
    ]


def _hidden(
    halves: _Recompute, table: str, verb: str, event: str, row: str, when: str
) -> tuple[str, str]:
    name = "vis_" + table + "_" + verb + "_hidden"
    pairs = _ONE_USER_ONE_FILE.format(user=row + ".user_id", asset=row + ".asset_id")
    return (name, _trigger(name, event, table, halves.whole(pairs), when=when))


def _hidden_alone() -> str:
    viewed = visibility_by_viewed.VIEWED_AT
    return (
        "(OLD.hidden IS NOT NEW.hidden AND OLD.user_id = NEW.user_id"
        " AND OLD.asset_id = NEW.asset_id AND (OLD."
        + viewed
        + " IS NULL) = (NEW."
        + viewed
        + " IS NULL))"
    )


def viewed_state(row: str) -> str:
    return "(" + row + "." + visibility_by_viewed.VIEWED_AT + " IS NOT NULL)"


def counted_state(row: str) -> str:
    return (
        "(" + row + ".hidden = 1 OR " + row + "." + visibility_by_viewed.VIEWED_AT + " IS NOT NULL)"
    )


def user_step(halves: _Recompute) -> list[str]:
    return [
        *visibility_moving.FINISH,
        visibility_settled.RUN_FOLD,
        "DELETE FROM visibility_refill WHERE user_id = NEW.user_id",
        "DELETE FROM visibility_owing WHERE user_id = NEW.user_id",
        *visibility_sums.DROPPED_FOR,
        *halves.rebuilt("NEW.user_id"),
        visibility_settled.DROP_USER_OWED.replace("<<USER>>", "NEW.user_id"),
    ]


def user_part_steps(halves: _Recompute) -> list[tuple[str, list[str]]]:
    return [
        ("user" + part, [fill.replace("<<USER>>", "NEW.user_id")])
        for part, fill in halves.user_parts().items()
    ]


LARGE_LIBRARY = "((SELECT COUNT(*) FROM (SELECT 1 FROM assets LIMIT <<N>>)) >= <<N>>)".replace(
    "<<N>>", str(visibility_deferred.DEFER_FROM)
)

_FILE_EVERY = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id) SELECT NEW.id, '"
    + visibility_deferred.GLOBAL
    + "', '' WHERE <<WHEN>> ON CONFLICT DO UPDATE SET after = ''"
)


_ROWS_TAKEN = "DELETE FROM viewer_assets WHERE user_id = NEW.id AND <<WHEN>>"


def _users(halves: _Recompute) -> _Named:
    if halves.version_13:
        role, arrives, when = halves.user("NEW.id"), halves.user("NEW.id"), ""
    else:
        small = (
            "INSERT INTO visibility_step_user (user_id) SELECT NEW.id WHERE NOT " + LARGE_LIBRARY
        )
        to_guest = "NEW.role <> 'admin' AND " + LARGE_LIBRARY
        role = [
            visibility_arrivals.granting("NEW.id"),
            small,
            visibility_refill.call("NEW.id", to_guest),
            _filled(_ROWS_TAKEN, WHEN=to_guest),
            _FILE_EVERY.replace("<<WHEN>>", LARGE_LIBRARY),
        ]
        to_admin = "NEW.role = 'admin' AND " + LARGE_LIBRARY
        arrives = [small, _FILE_EVERY.replace("<<WHEN>>", to_admin)]
        when = "OLD.role IS NOT NEW.role"
    return [
        ("vis_users_insert", _trigger("vis_users_insert", "INSERT", "users", arrives)),
        (
            "vis_users_role",
            _trigger("vis_users_role", "UPDATE OF role", "users", role, when=when),
        ),
        *_partner_triggers(),
    ]


def _on_table(name: str, ddl: str) -> tuple[str, str, str]:
    return (name, ddl.split(" ON ", 1)[1].split()[0], ddl)


def build(halves: _Recompute, watched: Sequence[Counted]) -> list[tuple[str, str, str]]:
    by_table = _watching(watched)
    panel = visibility_panel.triggers(halves, by_table.pop("assets", None))
    viewed = by_table.pop(visibility_by_viewed.TABLE)
    named = [
        *_folders(halves),
        panel.renamed,
        *_file_going(halves),
        *_pair(*panel.sized),
        *_memberships(halves, by_table),
        *_sites(halves),
        *_people(halves),
        *([] if halves.version_13 else _photo_sets()),
        *([] if halves.version_13 else _enriched_words()),
        *_grants(halves),
        *_hiding(halves, viewed),
        *_users(halves),
    ]
    made = [_on_table(name, ddl) for name, ddl in named]
    if not halves.version_13:
        made += panel.emptied + visibility_walls.triggers() + visibility_arrivals.triggers()
        folded = _trigger(
            "vis_filing_folded",
            "DELETE",
            "visibility_filing",
            [visibility_deferred.STILL_TAKES],
            when="OLD.takes = 1",
        )
        made.append(_on_table("vis_filing_folded", folded))
        for step, body in (
            ("user", user_step(halves)),
            *user_part_steps(halves),
            (visibility_refill.STEP, list(visibility_refill.STEP_BODY)),
            (visibility_owing.STEP, list(visibility_owing.STEP_BODY)),
            (visibility_deferred.WITHDRAW, list(visibility_deferred.WITHDRAW_BODY)),
            *hide_steps(),
            *visibility_settled.steps(),
            *halves.moving,
        ):
            name = "vis_recompute_" + step
            made.append(
                _on_table(
                    name, _trigger(name, "INSERT", RECOMPUTE + step, body, timing="INSTEAD OF")
                )
            )
    return made
