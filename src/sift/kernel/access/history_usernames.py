# SPDX-License-Identifier: AGPL-3.0-or-later
"""The username lines on a Site's thread: which usernames were put on it, and how each arrived."""

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access import sentences as say
from sift.kernel.access.history import VIAS, Actor, Event, by_of
from sift.kernel.access.history_actors import _names_of, _Who
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.sentences import SIFT, Piece, username_opens
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice
from sift.kernel.when import day_number

#: The usernames on this site, oldest first, grouped by day in Python. The nameless row is not a
#: username. Only usernames this viewer may be told about: one with a file they may be shown, by the
#: strict vault flag `:reveal_named`.
_SITE_USERNAMES = splice(
    """
SELECT un.id AS id, un.name AS name, un.person_id AS person_id, un.created_at AS created_at
  FROM usernames un
 WHERE un.site_id = :subject AND un.name <> ''
   AND ((:admin = 1 AND NOT EXISTS (SELECT 1 FROM asset_usernames any_file
                                    WHERE any_file.username_id = un.id))
        OR EXISTS (SELECT 1 FROM {{KEPT}} c
                    WHERE c.user_id = :viewer AND c.kind = 'username' AND c.object_id = un.id
                      AND c.permitted - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed END > 0))
 -- ordered by the clock: not every username has an id Sift minted in order; an old migration
 -- wrote random hex ones (access schema `_SITE_ONLY_ACCOUNT`)
 ORDER BY un.created_at ASC, COALESCE(un.name_sort, un.name) ASC, un.id ASC
""",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, reader=":viewer", kind="'username'", object_id="un.id"
    ),
)

#: How each username on this site arrived, from its `added` event, newest first.
_ARRIVALS = """
SELECT s.subject_id AS id, d.actor_kind AS actor_kind, d.actor_id AS actor_id,
       d.payload AS payload
  FROM workbench_decisions d
  JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'username'
 WHERE d.object_kind = 'site' AND d.object_id = ? AND d.verb = 'added'
 ORDER BY d.decided_at DESC, d.id DESC
"""


def _arrival_of(row: Row | None, who: _Who | None) -> tuple[Actor, str | None, str, bool]:
    """Who a username's arrival names and by what name, the task's phrase, and whether it is a
    backfill."""
    if row is None or who is None:
        return Actor.SOMEBODY, None, "", False
    kind, by = row["actor_kind"], row["actor_id"]
    if kind == "sift" and by:
        return Actor.SIFT, None, str(by), False
    if kind == "user" and by:
        return *who.of(str(by)), "", False
    backfilled = '"backfilled"' in str(row["payload"] or "")
    return Actor.SOMEBODY, None, "", backfilled


def _username_events(
    own: Piece,
    rows: Sequence[Row],
    arrivals: Sequence[Row] = (),
    who: _Who | None = None,
) -> list[Event]:
    """One line per day of usernames put on a site, each named and linked (`username_opens`), past
    `sentences.FEED_MOST` folded in place."""
    told: dict[str, Row] = {}
    for one in arrivals:
        told.setdefault(str(one["id"]), one)
    days: dict[tuple[int, Actor, str | None, str, bool], list[Row]] = {}
    for row in rows:
        actor, name, via, untold = _arrival_of(told.get(str(row["id"])), who)
        key = (day_number(int(row["created_at"])), actor, name, via, untold)
        days.setdefault(key, []).append(row)
    events: list[Event] = []
    for (_day, actor, name, via, untold), day_rows in days.items():
        named = [
            say.thing(
                "username",
                str(row["id"]),
                str(row["name"]),
                href=username_opens(
                    str(row["id"]), None if row["person_id"] is None else str(row["person_id"])
                ),
            )
            for row in day_rows
        ]
        how = say.from_pass(via, len(named))
        events.append(
            Event(
                at=max(int(row["created_at"]) for row in day_rows),
                actor=actor,
                actor_name=SIFT if actor is Actor.SIFT else name,
                kind="filed",
                pieces=say.usernames_added(
                    by_of(actor, name),
                    own,
                    named,
                    how if actor is Actor.SIFT else "",
                    untold=untold,
                ),
                via=via if via in VIAS else None,
            )
        )
    return events


async def site_username_lines(
    database: Database, viewer: Viewer, own: Piece, here: set[str]
) -> list[Event]:
    """The username lines of one Site's thread."""
    arrivals = (
        list(await database.fetch_all(_ARRIVALS, (own.id,)))
        if {"workbench_decisions", "workbench_decision_subjects"} <= here
        else []
    )
    users = [str(one["actor_id"]) for one in arrivals if one["actor_kind"] == "user"]
    return _username_events(
        own,
        await database.fetch_all(
            _SITE_USERNAMES,
            {
                "viewer": viewer.id,
                "reveal_named": 1 if viewer.show_hidden else 0,
                "subject": own.id,
                "admin": 1 if viewer.is_admin else 0,
            },
        ),
        arrivals,
        _Who(viewer=viewer, names=await _names_of(database, users)),
    )
