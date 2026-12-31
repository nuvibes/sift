# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which files are shared with a guest, and which are withheld from one, by any route: the two
halves of a tile's sharing mark (`GrantMark.shared`, `GrantMark.restricted`) as lists of files."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from sift.kernel.access import visibility_tables as vt
from sift.kernel.access.kept_counts import CountsOf, kept_counts
from sift.kernel.sql_splice import splice

if TYPE_CHECKING:
    from sift.kernel.db import Database, Row

#: The files any guest can see, off the verdicts kept for each. A guest whose sign-in is off is
#: counted, as the mark counts them.
SHARED_FILES = (
    "SELECT gv.asset_id FROM users gu CROSS JOIN viewer_assets gv ON gv.user_id = gu.id"
    " WHERE gu.role <> 'admin'"
)

SHARED_FILE = (
    "EXISTS (SELECT 1 FROM users gu CROSS JOIN viewer_assets gv"
    " ON gv.user_id = gu.id AND gv.asset_id = a.id WHERE gu.role <> 'admin')"
)

_WITHHELD = (
    "SELECT object_id FROM acl_grants WHERE object_type = '{{KIND}}' AND effect = 'restrict'"
)


def _reached(kind: str, pairs: str, at: str) -> str:
    """The files under everything of one kind withheld from a guest, by the reach a grant on it
    has (`pairs`), its one object `at` widened to all of them."""
    if pairs.count("= " + at) != 1:  # pragma: no cover (an edit that broke the seam)
        raise RuntimeError(f"the files a {kind} reaches must name it in exactly one place")
    every = pairs.replace("= " + at, "IN (" + splice(_WITHHELD, KIND=kind) + ")")
    return "SELECT asset_id FROM (" + every.format(user="NULL") + ")"  # noqa: S608


#: The files a restrict reaches: a restrict always wins, so each is withheld from whoever it names.
RESTRICTED_FILES = " UNION ALL ".join(
    (
        "SELECT object_id AS asset_id FROM acl_grants"
        " WHERE object_type = 'item' AND effect = 'restrict'",
        _reached("root", vt._ONE_USER_IN_ROOT, "{root}"),
        _reached("folder", vt._ONE_USER_UNDER_FOLDER, "{folder}"),
        *(_reached(kind, pairs, "{object}") for kind, pairs in vt._MEMBERS_OF.items()),
        "SELECT id FROM assets WHERE EXISTS (SELECT 1 FROM acl_grants"
        " WHERE object_type = 'global' AND effect = 'restrict')",
    )
)

#: A file in either list once, with both facts: 1 shared, 2 restricted, 3 both.
_WAYS = """
SELECT asset_id, MAX(way = 1) + 2 * MAX(way = 2) AS ways
  FROM (SELECT asset_id, 1 AS way FROM ({{SHARED}})
        UNION ALL SELECT asset_id, 2 FROM ({{RESTRICTED}}))
 GROUP BY asset_id"""

SHARING_OF_FILES = splice(_WAYS, SHARED=SHARED_FILES, RESTRICTED=RESTRICTED_FILES)

#: The word for a file in both lists, which the Sharing status column counts under each.
BOTH_WAYS = "both"

#: The word for each of `SHARING_OF_FILES`, joined as `fx`; a file in neither list is `none`.
SHARING_WORD = (
    "CASE fx.ways WHEN 1 THEN 'shared' WHEN 2 THEN 'restricted' WHEN 3 THEN '"
    + BOTH_WAYS
    + "' ELSE 'none' END"
)

#: The guests whose files are stepped through beside the viewer's own; any more are asked about
#: each file still left.
_ABREAST: Final = 16
#: The viewer's files a guest's must be one in, together, before the lists are stepped through:
#: fewer are cheaper listed.
_ONE_IN: Final = 2

_GUESTS = splice(
    """
SELECT u.id, COALESCE(k.permitted, 0) AS files,
       (SELECT COALESCE(SUM(m.permitted), 0) FROM {{KEPT}} m WHERE m.user_id = :viewer) AS mine
  FROM users u LEFT JOIN {{KEPT}} k ON k.user_id = u.id
 WHERE u.role <> 'admin' AND EXISTS (SELECT 1 FROM viewer_assets g WHERE g.user_id = u.id)
 ORDER BY files DESC, u.id
""",
    KEPT=kept_counts(CountsOf.LIBRARY, "permitted", reader=None),
)

# Each list is read in the order of its files, so EXCEPT steps through them side by side: no file
# is looked up and none is sorted.
_NOT_THEIRS = " ".join(
    "EXCEPT SELECT asset_id FROM viewer_assets"  # noqa: S608 (a number of this module's own)
    f" WHERE user_id = json_extract(:guests, '$[{at}]')"
    for at in range(_ABREAST)
)

#: The viewer's files no guest sees.
_UNSHARED = splice(
    """
  SELECT asset_id FROM (
    SELECT asset_id FROM viewer_assets
     WHERE user_id = :viewer AND (:reveal = 1 OR concealed = 0)
    {{NOT_THEIRS}}
    ORDER BY asset_id) l
   WHERE :others IS NULL OR NOT EXISTS (
     SELECT 1 FROM json_each(:others) o CROSS JOIN viewer_assets g
        ON g.user_id = o.value AND g.asset_id = l.asset_id)
""",
    NOT_THEIRS=_NOT_THEIRS,
)

# Few where guests see much, so a wall of the shared files is counted by what it leaves out.
_UNSHARED_TOTAL = splice(
    """
SELECT COUNT(*) AS files,
       COALESCE(SUM(CASE WHEN :named = 1 OR v.concealed = 0 THEN a.size_bytes END), 0) AS bytes
  FROM ({{UNSHARED}}) l
  CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = l.asset_id
  CROSS JOIN assets a ON a.id = l.asset_id
""",
    UNSHARED=_UNSHARED,
)

_SHARING_COUNTS = splice(
    """
WITH mine(files) AS MATERIALIZED (
  SELECT COUNT(*) FROM viewer_assets v
   WHERE v.user_id = :viewer AND (:reveal = 1 OR v.concealed = 0)
), unshared(files) AS MATERIALIZED (
  SELECT COUNT(*) FROM ({{UNSHARED}})
), restricted(files, shared) AS MATERIALIZED (
  SELECT COUNT(*), COALESCE(SUM({{SHARED}}), 0)
    FROM (SELECT DISTINCT asset_id AS id FROM ({{RESTRICTED}})) a
    CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = a.id
   WHERE :reveal = 1 OR v.concealed = 0
)
SELECT 'shared' AS facet_value,
       (SELECT files FROM mine) - (SELECT files FROM unshared) - r.shared AS files
  FROM restricted r
UNION ALL SELECT 'restricted', files - shared FROM restricted
UNION ALL SELECT '{{BOTH}}', shared FROM restricted
""",
    UNSHARED=_UNSHARED,
    SHARED=SHARED_FILE,
    RESTRICTED=RESTRICTED_FILES,
    BOTH=BOTH_WAYS,
)


async def _lists_asked(database: Database, viewer_id: str, reveal: int) -> dict[str, object] | None:
    """What the lists stepped through bind; None where guests see too few files for that to be the
    cheaper read."""
    guests = await database.fetch_all(_GUESTS, {"viewer": viewer_id})
    theirs = sum(int(row["files"]) for row in guests)
    if not guests or theirs * _ONE_IN < int(guests[0]["mine"]):
        return None
    ids = [str(row["id"]) for row in guests]
    others = ids[_ABREAST:]
    return {
        "viewer": viewer_id,
        "reveal": reveal,
        "guests": json.dumps(ids[:_ABREAST]),
        "others": json.dumps(others) if others else None,
    }


async def unshared_total(
    database: Database, viewer_id: str, *, reveal: int, named: int
) -> tuple[int, int] | None:
    """`(files, bytes)` an admin's wall of shared files leaves out; None as `sharing_counts`."""
    asked = await _lists_asked(database, viewer_id, reveal)
    if asked is None:
        return None
    # nosemgrep: sift-no-string-built-sql (module constants)
    [row] = await database.fetch_all(_UNSHARED_TOTAL, asked | {"named": named})
    return int(row["files"]), int(row["bytes"])


async def sharing_counts(database: Database, viewer_id: str, reveal: int) -> list[Row] | None:
    """How many of an admin's files are shared, restricted and both, as the Sharing status column
    counts them; None where guests see too few files for this to be the cheaper read."""
    asked = await _lists_asked(database, viewer_id, reveal)
    if asked is None:
        return None
    # nosemgrep: sift-no-string-built-sql (module constants)
    rows = await database.fetch_all(_SHARING_COUNTS, asked)
    return [row for row in rows if row["files"]]
