# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the pages of a large loss still owe the pairs one page's cards are a side of.

The view of the pairs answers for every pair the owed files touch. A page draws a few cards, so this
starts from the owed files that are in one of them and reads their other side alone. The two add up
a file the same way, and a test holds them to one answer."""

from __future__ import annotations

from typing import Final

from sift.kernel.access.sites import SITE_REACH
from sift.kernel.access.visibility_kinds import _KERNEL_COUNTED, PAIRED
from sift.kernel.sql_splice import splice

_FILED: Final = {one.kind: (one.source, one.column) for one in _KERNEL_COUNTED}
_KINDS: Final = sorted({kind for pair in PAIRED for kind in pair})

#: A Site's pairs are kept by the usernames under it.
_SIDE: Final = "CASE :kind WHEN 'site' THEN 'username' ELSE :kind END"
_FILES: Final = (
    "visibility_owing g CROSS JOIN visibility_owed o ON +o.user_id = g.user_id AND +o.owed = 1"
)


def _paired_with(kind: str) -> str:
    """The kinds kept in a pair with this one."""
    return ", ".join(f"'{b if a == kind else a}'" for a, b in PAIRED if kind in (a, b))


def _held(kind: str) -> str:
    table, column = _FILED[kind]
    # The + keeps the walk on the file's own members: by card, each file asks for every card.
    return (
        f"SELECT o.asset_id, o.concealed, m.{column} FROM {_FILES}"  # noqa: S608
        f" CROSS JOIN {table} m ON m.asset_id = o.asset_id WHERE {_SIDE} = '{kind}'"
        f" AND g.user_id = :viewer AND +m.{column} IN (SELECT id FROM card)"
    )


def _beside(kind: str) -> str:
    table, column = _FILED[kind]
    return (
        f"SELECT t.id AS id, '{kind}' AS kind, m.{column} AS partner, t.n AS n, t.c AS c"  # noqa: S608
        f" FROM moved t CROSS JOIN {table} m ON m.asset_id = t.asset_id"
        f" WHERE {_SIDE} IN ({_paired_with(kind)})"
    )


# `moved` is how far each file moves a pair, as in `visibility_due`: a file whose members were read
# before they changed (`r`) gives what it has now, and takes the members read (`b`, `bb`) off. Every
# paired kind is marked with the others, so the card's side answers for both.
PAIRS_OF_CARDS: Final = splice(
    """WITH RECURSIVE card(id) AS MATERIALIZED (
  SELECT value FROM json_each(:ids) WHERE :kind != 'site'
  UNION SELECT ac.id FROM ({{SITE_REACH}}) li JOIN usernames ac ON ac.site_id = li.site_id
   WHERE :kind = 'site' AND li.ancestor_id IN (SELECT value FROM json_each(:ids))
), held(asset_id, was, id) AS ({{HELD}}
), moved(asset_id, id, n, c) AS MATERIALIZED (
  SELECT h.asset_id, h.id,
         (v.asset_id IS NOT NULL) - (h.was IS NOT NULL AND r.asset_id IS NULL),
         COALESCE(v.concealed, 0) - (r.asset_id IS NULL) * COALESCE(h.was, 0)
    FROM held h
    LEFT JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = h.asset_id
    LEFT JOIN visibility_members r ON r.asset_id = h.asset_id AND r.side = 0 AND r.object_id = ''
         AND r.kind = '#' || {{SIDE}}
   WHERE v.concealed IS NOT h.was OR r.asset_id IS NOT NULL
)
SELECT json_group_array(json_array(id, kind, partner, n, c)) FROM (
  SELECT id, kind, partner, SUM(n) AS n, SUM(c) AS c FROM ({{BESIDE}}
    UNION ALL
    SELECT b.object_id, bb.kind, bb.object_id, -b.n * bb.n, -b.n * bb.n * o.concealed
      FROM {{FILES}}
      CROSS JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0
           AND b.kind = {{SIDE}}
      CROSS JOIN visibility_members bb ON bb.asset_id = o.asset_id AND bb.side = 0
           AND ({{PAIRED}})
     WHERE g.user_id = :viewer AND o.concealed IS NOT NULL
       AND b.object_id IN (SELECT id FROM card)
  ) GROUP BY id, kind, partner)""",
    SITE_REACH=SITE_REACH,
    SIDE=_SIDE,
    FILES=_FILES,
    HELD=" UNION ALL ".join(map(_held, _KINDS)),
    BESIDE=" UNION ALL ".join(map(_beside, _KINDS)),
    PAIRED=" OR ".join(
        f"bb.kind = '{kind}' AND b.kind IN ({_paired_with(kind)})" for kind in _KINDS
    ),
)
