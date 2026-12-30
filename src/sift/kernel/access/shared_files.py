# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which files are shared with a guest, and which are withheld from one, by any route: the two
halves of a tile's sharing mark (`GrantMark.shared`, `GrantMark.restricted`) as lists of files."""

from __future__ import annotations

from sift.kernel.access import visibility_tables as vt
from sift.kernel.sql_splice import splice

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
