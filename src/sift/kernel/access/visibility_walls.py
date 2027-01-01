# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import TYPE_CHECKING

from sift.kernel.access import visibility_tables as vt

if TYPE_CHECKING:
    from sift.kernel.db import Connection

CREATE = """
CREATE TABLE IF NOT EXISTS viewer_wall_totals (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind      TEXT NOT NULL,
  permitted INTEGER NOT NULL DEFAULT 0,
  shown     INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, kind)
) WITHOUT ROWID
"""

_ENSURED = (
    "INSERT INTO viewer_wall_totals (user_id, kind)"
    " SELECT <<ROW>>.user_id, <<ROW>>.kind WHERE (<<DP>> > 0 OR <<DS>> > 0)"
    " AND NOT EXISTS (SELECT 1 FROM viewer_wall_totals"
    " WHERE user_id = <<ROW>>.user_id AND kind = <<ROW>>.kind)"
)
_MOVED = (
    "UPDATE viewer_wall_totals SET permitted = permitted + <<DP>>, shown = shown + <<DS>>"
    " WHERE user_id = <<ROW>>.user_id AND kind = <<ROW>>.kind"
)
_EMPTIED = (
    "DELETE FROM viewer_wall_totals"
    " WHERE user_id = <<ROW>>.user_id AND kind = <<ROW>>.kind AND permitted <= 0"
)
_REFILLED = (
    " AND NOT EXISTS (SELECT 1 FROM visibility_refill r"
    " WHERE r.user_id = OLD.user_id AND r.after = '')"
)
_ALIVE = "(<<ROW>>.permitted > 0)"
_SHOWN = "(<<ROW>>.permitted - <<ROW>>.concealed > 0)"

_ROWS = (
    "SELECT user_id, kind, SUM(permitted > 0) AS permitted,"
    " SUM(permitted - concealed > 0) AS shown"
    " FROM viewer_entity_counts WHERE permitted > 0 GROUP BY user_id, kind"
)
CLEAR = "DELETE FROM viewer_wall_totals"
FILL = "INSERT INTO viewer_wall_totals (user_id, kind, permitted, shown) " + _ROWS

DIFFERENCES = (
    "WITH fresh AS MATERIALIZED (" + _ROWS + ")"  # noqa: S608
    " SELECT 'wall total missing' AS what, user_id || '/' || kind,"
    " permitted || '/' || shown, permitted FROM ("
    "SELECT user_id, kind, permitted, shown FROM fresh"
    " EXCEPT SELECT user_id, kind, permitted, shown FROM viewer_wall_totals)"
    " UNION ALL SELECT 'wall total extra', user_id || '/' || kind,"
    " permitted || '/' || shown, permitted FROM ("
    "SELECT user_id, kind, permitted, shown FROM viewer_wall_totals"
    " EXCEPT SELECT user_id, kind, permitted, shown FROM fresh)"
)


def _one(event: str, dp: str, ds: str, row: str) -> tuple[str, str, str]:
    from sift.kernel.access import visibility as v

    name = "vis_wall_totals_" + event.split()[0].lower()
    body = [vt._filled(one, ROW=row, DP=dp, DS=ds) for one in (_ENSURED, _MOVED, _EMPTIED)]
    when = dp + " != 0 OR " + ds + " != 0"
    if event == "DELETE":
        when = "(" + when + ")" + _REFILLED
    return (
        name,
        "viewer_entity_counts",
        v._trigger(name, event, "viewer_entity_counts", body, when=when),
    )


def triggers() -> list[tuple[str, str, str]]:

    alive_new, shown_new = vt._filled(_ALIVE, ROW="NEW"), vt._filled(_SHOWN, ROW="NEW")
    alive_old, shown_old = vt._filled(_ALIVE, ROW="OLD"), vt._filled(_SHOWN, ROW="OLD")
    return [
        _one("INSERT", alive_new, shown_new, "NEW"),
        _one("DELETE", "-" + alive_old, "-" + shown_old, "OLD"),
        _one(
            "UPDATE OF permitted, concealed",
            "(" + alive_new + " - " + alive_old + ")",
            "(" + shown_new + " - " + shown_old + ")",
            "NEW",
        ),
    ]


async def fill(connection: Connection) -> None:
    await connection.execute(CLEAR)
    await connection.execute(FILL)  # nosemgrep: sift-no-string-built-sql


async def total_the_walls(connection: Connection) -> None:
    from sift.kernel.access import visibility as v
    from sift.kernel.access import visibility_settled

    for table in (CREATE, visibility_settled.CREATE):
        await connection.execute(table)
    await v._drop_triggers(connection)
    await fill(connection)
    await v._create_triggers(connection)
    v.log.info("visibility.walls_totalled")
