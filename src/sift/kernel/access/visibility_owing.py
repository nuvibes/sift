# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import visibility_sums
from sift.kernel.access import visibility_tables as vt
from sift.kernel.db import Connection

CREATE = """
CREATE TABLE IF NOT EXISTS visibility_owing (
  user_id TEXT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  theirs  INTEGER NOT NULL DEFAULT 0,
  behind  INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID
"""
COLUMNS = ("theirs", "behind")
CLEAR = "DELETE FROM visibility_owing"
PAID = (
    "DELETE FROM visibility_owing WHERE NOT (EXISTS (SELECT 1 FROM visibility_owed o"  # noqa: S608
    " WHERE o.owed = 1 AND o.user_id = visibility_owing.user_id) OR "
    + visibility_sums.LEFT_FOR.format(user="visibility_owing.user_id")
    + ")"
)

_OWED = (
    "INSERT INTO visibility_owed (asset_id, user_id, concealed, owed)"
    " SELECT v.asset_id, v.user_id, v.concealed, 1 FROM viewer_assets v"
    " WHERE v.user_id <<IS_READER>> AND v.asset_id IN (<<FILES>>)<<LOST>> AND <<WHEN>>"
    " AND NOT EXISTS (SELECT 1 FROM visibility_refill"
    " WHERE user_id = v.user_id AND v.asset_id > after)"
    " ON CONFLICT DO NOTHING"
)
_NAMED = "EXISTS (SELECT 1 FROM visibility_owing w WHERE w.user_id = <<WHO>>)"
FEWER_LEFT = (
    "(<<WEIGHED>> >= MAX(COALESCE((SELECT s.permitted FROM viewer_stats s"  # noqa: S608
    " WHERE s.user_id = <<WHO>>), 0) * (1 + " + _NAMED + "), 1))"
)


_NUMBERS = "(user_id, permitted, concealed, permitted_bytes, concealed_bytes)"
_ADDED = (
    " ON CONFLICT (user_id) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed,"
    " permitted_bytes = permitted_bytes + excluded.permitted_bytes,"
    " concealed_bytes = concealed_bytes + excluded.concealed_bytes"
)
_SUMS = "SELECT <<USER>>, SUM(<<N>>), SUM(<<C>>), SUM(<<B>>), SUM(<<CB>>) FROM <<PAIRS>> GROUP BY 1"
_SUMMED = (
    f"INSERT INTO viewer_stats {_NUMBERS} {_SUMS}"
    " HAVING SUM(<<N>>) != 0 OR SUM(<<C>>) != 0 OR SUM(<<B>>) != 0 OR SUM(<<CB>>) != 0" + _ADDED
)
_SIZE = "COALESCE(a.size_bytes, 0)"
_WAS_SIZE = "COALESCE(b.bytes, a.size_bytes, 0)"


def _total_moved(pairs: str, *, back: bool = False) -> str:
    sign = "-" if back else ""
    return vt._filled(
        _SUMMED,
        USER="o.user_id",
        N=sign + "((v.asset_id IS NOT NULL) - (o.concealed IS NOT NULL))",
        C=sign + "(COALESCE(v.concealed, 0) - COALESCE(o.concealed, 0))",
        B=f"{sign}((v.asset_id IS NOT NULL) * {_SIZE} - (o.concealed IS NOT NULL) * {_WAS_SIZE})",
        CB=f"{sign}(COALESCE(v.concealed, 0) * {_SIZE} - COALESCE(o.concealed, 0) * {_WAS_SIZE})",
        PAIRS=pairs,
    )


_NOW = (
    " LEFT JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " LEFT JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0 AND b.kind = ''"
    " AND b.object_id = '' LEFT JOIN assets a ON a.id = o.asset_id"
    " WHERE (v.concealed IS NOT o.concealed OR b.asset_id IS NOT NULL)"
)
# quirk: SQLite may build an automatic index again for every row a trigger runs on
_THEIR_PAIRS = (
    "visibility_owing g CROSS JOIN (SELECT NULL AS asset_id WHERE 0 UNION <<FILES>>) f"
    " CROSS JOIN visibility_owed o ON o.asset_id = f.asset_id AND o.user_id = g.user_id"
    " AND o.owed = <<OWED>>"
)
_TOUCHED = "SELECT t.asset_id FROM visibility_owed t WHERE t.owed = 0"


def _theirs(files: str, *, owed: int) -> str:
    return vt._filled(_THEIR_PAIRS, FILES=files, OWED=str(owed)) + _NOW


def gives_back(files: str) -> str:
    return _total_moved(_theirs(files, owed=1), back=True)


def takes_in(files: str) -> str:
    return _total_moved(_theirs(files, owed=0))


TAKES_IN_TOUCHED = takes_in(_TOUCHED)
GIVES_BACK_TOUCHED = _total_moved(_theirs(_TOUCHED, owed=0), back=True)

_ANY_BEHIND = "SELECT 1 WHERE EXISTS (SELECT 1 FROM visibility_owing WHERE behind = 1)"
_BEHIND = "SELECT user_id FROM visibility_owing WHERE behind = 1"
CATCH_UP = "catch_up"
CATCH_UP_BODY = (
    _total_moved(
        f"({_ANY_BEHIND}) n CROSS JOIN visibility_owed o CROSS JOIN visibility_owing g"
        " ON g.user_id = o.user_id AND g.behind = 1 AND o.owed = 1" + _NOW
    ),
    vt._filled(
        _SUMMED,
        USER="s.user_id",
        N="s.permitted",
        C="s.concealed",
        B="s.permitted_bytes",
        CB="s.concealed_bytes",
        PAIRS=f"visibility_summed_library s WHERE s.user_id IN ({_BEHIND})",
    ),
    f"DELETE FROM visibility_summed_library WHERE user_id IN ({_BEHIND})",  # noqa: S608
    "UPDATE visibility_owing SET behind = 0 WHERE behind = 1",
)
RUN_CATCH_UP = "INSERT INTO visibility_step_catch_up (user_id) VALUES (NULL)"

TOTAL_FROM_ROWS = (
    "INSERT INTO viewer_stats (user_id, permitted, concealed, permitted_bytes, concealed_bytes)"  # noqa: S608
    " SELECT g.user_id, COUNT(v.asset_id), COALESCE(SUM(v.concealed), 0),"
    f" COALESCE(SUM({_SIZE}), 0), COALESCE(SUM({_SIZE} * v.concealed), 0)"
    " FROM visibility_owing g LEFT JOIN visibility_refill r ON r.user_id = g.user_id"
    " LEFT JOIN viewer_assets v ON v.user_id = g.user_id"
    " AND (r.user_id IS NULL OR v.asset_id <= r.after)"
    " LEFT JOIN assets a ON a.id = v.asset_id WHERE true GROUP BY g.user_id"
    " ON CONFLICT (user_id) DO UPDATE"
    " SET permitted = excluded.permitted, concealed = excluded.concealed,"
    " permitted_bytes = excluded.permitted_bytes, concealed_bytes = excluded.concealed_bytes"
)
NEVER_OWED = (
    TOTAL_FROM_ROWS,
    "DELETE FROM visibility_summed_library WHERE user_id IN (SELECT user_id FROM visibility_owing)",
)

ABOUT_TO_SETTLE = vt._filled(
    _SUMMED,
    USER="o.user_id",
    N="(d.asset_id IS NOT NULL) - (v.asset_id IS NOT NULL)",
    C="COALESCE(d.concealed, 0) - COALESCE(v.concealed, 0)",
    B=f"((d.asset_id IS NOT NULL) - (v.asset_id IS NOT NULL)) * {_SIZE}",
    CB=f"(COALESCE(d.concealed, 0) - COALESCE(v.concealed, 0)) * {_SIZE}",
    PAIRS="visibility_owing g CROSS JOIN visibility_pending p ON p.user_id = g.user_id"
    " CROSS JOIN visibility_owed o ON o.asset_id = p.asset_id AND o.user_id = p.user_id"
    " AND o.owed = 1"
    " LEFT JOIN visibility_decided d ON d.user_id = p.user_id AND d.asset_id = p.asset_id"
    " LEFT JOIN viewer_assets v ON v.user_id = p.user_id AND v.asset_id = p.asset_id"
    " LEFT JOIN assets a ON a.id = p.asset_id WHERE true",
)

TOTAL = "total"
TOTAL_BODY = (
    f"INSERT INTO viewer_stats {_NUMBERS} VALUES (NEW.user_id, NEW.permitted, NEW.concealed,"  # noqa: S608
    " NEW.permitted_bytes, NEW.concealed_bytes)" + _ADDED,
)
_TAKEN = vt._filled(
    f"INSERT INTO visibility_step_total {_NUMBERS} {_SUMS}",
    USER="v.user_id",
    N="<<GONE>>",
    C="<<HELD>>",
    B=f"<<GONE>> * {_SIZE}",
    CB=f"<<HELD>> * {_SIZE}",
    PAIRS="viewer_assets v CROSS JOIN visibility_owed o"
    " ON o.asset_id = v.asset_id AND o.user_id = v.user_id AND o.owed = 1"
    " JOIN assets a ON a.id = v.asset_id"
    " WHERE v.user_id <<IS_READER>> AND v.asset_id IN (<<FILES>>)<<LOST>> AND <<WHEN>>",
)
STEP = "owing"
CREATE_STEP = (
    "CREATE VIEW IF NOT EXISTS visibility_step_owing (user_id, weighed)"
    " AS SELECT NULL, NULL WHERE 0"
)
CREATE_STEPS = {
    STEP: CREATE_STEP,
    TOTAL: f"CREATE VIEW IF NOT EXISTS visibility_step_total {_NUMBERS}"
    " AS SELECT NULL, NULL, NULL, NULL, NULL WHERE 0",
}
STEP_BODY = (
    vt._filled(
        "INSERT INTO visibility_owing (user_id, theirs, behind)"
        " SELECT NEW.user_id, <<FEWER_LEFT>>, 1"
        " WHERE EXISTS (SELECT 1 FROM visibility_owed WHERE user_id = NEW.user_id AND owed = 1)"
        " ON CONFLICT (user_id) DO UPDATE SET theirs = MAX(theirs, excluded.theirs)",
        FEWER_LEFT=vt._filled(FEWER_LEFT, WEIGHED="NEW.weighed", WHO="NEW.user_id"),
    ),
)
_OWING = (
    "INSERT INTO visibility_step_owing (user_id, weighed) SELECT u.id, <<WEIGHED>> FROM users u"
    " WHERE u.id <<IS_READER>> AND <<WHEN>>"
)
JUST_OWED = "changes()"
_OF_THE_THING = (
    "COALESCE((SELECT c.permitted FROM viewer_entity_counts c WHERE c.user_id = u.id"
    " AND c.kind = :kind AND c.object_id = :id), 0)"
)


def lost(
    reader: str,
    files: str,
    when: str,
    *,
    still_theirs: bool = False,
    taking: str = JUST_OWED,
    the_thing: bool = False,
) -> list[str]:
    if the_thing:
        taking = _OF_THE_THING
    weighed = f"({taking})" if still_theirs else f"2 * ({taking})"
    return [
        vt._filled(
            one,
            IS_READER=reader,
            FILES=files,
            WHEN=when,
            WEIGHED=weighed,
            LOST=" AND v.concealed = 0" if still_theirs else "",
            GONE="0" if still_theirs else "-1",
            HELD="1" if still_theirs else "-v.concealed",
        )
        for one in (_OWED, _OWING, RUN_CATCH_UP, _TAKEN)
    ]


_NAMED_BY_A_PAGE = (
    "INSERT INTO visibility_step_owing (user_id, weighed) SELECT :user, 2 * COALESCE("
    "CASE WHEN :kind IN ('global', 'root')"
    " THEN (SELECT permitted FROM viewer_stats WHERE user_id = :user)"
    " ELSE (SELECT permitted FROM viewer_entity_counts WHERE user_id = :user AND kind = :kind"
    " AND object_id = :object) END, 0) WHERE EXISTS (SELECT 1 FROM visibility_pending)"
)
COUNTS_DROPPED = 25_000
_NOTHING_LEFT = (
    "INSERT INTO visibility_step_refill (user_id) SELECT u.id FROM users u WHERE u.id = :user"
    " AND u.role <> 'admin' AND NOT EXISTS (SELECT 1 FROM acl_grants g"
    " WHERE g.subject_user_id = u.id AND g.effect = 'share') AND (SELECT COUNT(*) FROM ("
    "SELECT 1 FROM viewer_entity_counts WHERE user_id = :user"
    " UNION ALL SELECT 1 FROM viewer_pair_counts WHERE user_id = :user LIMIT :most + 1)) <= :most"
)


async def name_the_reader(connection: Connection, user: str, kind: str, thing: str) -> None:
    await connection.execute(_NAMED_BY_A_PAGE, {"user": user, "kind": kind, "object": thing})
    await connection.execute(RUN_CATCH_UP)


async def drop_where_nothing_is_left(connection: Connection, user: str) -> None:
    await connection.execute(_NOTHING_LEFT, {"user": user, "most": COUNTS_DROPPED})
