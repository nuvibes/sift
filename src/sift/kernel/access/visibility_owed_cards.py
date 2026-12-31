# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the pages of a large loss still owe the pairs one page's cards are a side of.

The view of the pairs answers for every pair the owed files touch. A page draws a few cards, so this
starts from the owed files that are in one of them and reads their other side alone. The two add up
a file the same way, and a test holds them to one answer."""

from __future__ import annotations

from typing import Final

from sift.kernel.access.sites import SITE_REACH
from sift.kernel.access.visibility_due import OWED, SUMMED, THEIRS
from sift.kernel.access.visibility_kinds import _KERNEL_COUNTED, PAIRED
from sift.kernel.access.visibility_sums import PAIRS
from sift.kernel.sql_splice import splice

_FILED: Final = {one.kind: (one.source, one.column) for one in _KERNEL_COUNTED}
_KINDS: Final = sorted({kind for pair in PAIRED for kind in pair})
_PAIRED_FILED: Final = {kind: _FILED[kind] for kind in _KINDS}

#: A Site's pairs are kept by the usernames under it.
_SIDE: Final = "CASE :kind WHEN 'site' THEN 'username' ELSE :kind END"
# The pairs they have, as `visibility_due.KEPT_OF_THEIRS` is for things.
_KEPT: Final = (
    "visibility_owing g CROSS JOIN viewer_pair_counts c ON c.user_id = g.user_id AND g.theirs = 1"
)


def _paired_with(kind: str) -> str:
    """The kinds kept in a pair with this one."""
    return ", ".join(f"'{b if a == kind else a}'" for a, b in PAIRED if kind in (a, b))


def _held(files: str) -> str:
    """The files that are in a card: the table of the cards' kind alone is reached. One SELECT, as
    it is written in again wherever it is named."""
    joins = "".join(
        f" LEFT JOIN {table} {kind} ON {_SIDE} = '{kind}' AND {kind}.asset_id = o.asset_id"
        for kind, (table, _column) in _PAIRED_FILED.items()
    )
    card = ", ".join(f"{kind}.{column}" for kind, (_table, column) in _PAIRED_FILED.items())
    return (
        f"SELECT o.asset_id, o.concealed, COALESCE({card}) FROM {files}{joins}"  # noqa: S608
        f" WHERE g.user_id = :viewer AND COALESCE({card}) IN (SELECT id FROM card)"
    )


def _beside(kind: str) -> str:
    table, column = _FILED[kind]
    return (
        f"SELECT t.id AS id, '{kind}' AS kind, m.{column} AS partner, t.n AS n, t.c AS c"  # noqa: S608
        f" FROM moved t CROSS JOIN {table} m ON m.asset_id = t.asset_id"
        f" WHERE {_SIDE} IN ({_paired_with(kind)})"
    )


def _kept_of(card: str, other: str) -> str:
    return (
        f"SELECT c.id_{card}, c.kind_{other}, c.id_{other}, -c.permitted, -c.concealed"  # noqa: S608
        f" FROM {_KEPT} AND c.kind_{card} = {_SIDE}"
        f" WHERE g.user_id = :viewer AND c.id_{card} IN (SELECT id FROM card)"
    )


def _summed_of(card: str, other: str) -> str:
    """What is already added up of the cards' pairs."""
    return (
        f"SELECT s.id_{card}, s.kind_{other}, s.id_{other}, s.permitted, s.concealed"  # noqa: S608
        f" FROM {SUMMED.format(table=PAIRS)} AND s.kind_{card} = {_SIDE}"
        f" WHERE g.user_id = :viewer AND s.id_{card} IN (SELECT id FROM card)"
    )


# `moved` is how far each file moves a pair, as in `visibility_due`: a file whose members were read
# before they changed (`r`) gives what it has now, and takes the members read (`b`, `bb`) off. Every
# paired kind is marked with the others, so the card's side answers for both. For a reader read from
# the files still theirs it is each of those, and the counts as they are kept are taken off.
PAIRS_OF_CARDS: Final = splice(
    """WITH RECURSIVE card(id) AS MATERIALIZED (
  SELECT value FROM json_each(:ids) WHERE :kind != 'site'
  UNION SELECT ac.id FROM ({{SITE_REACH}}) li JOIN usernames ac ON ac.site_id = li.site_id
   WHERE :kind = 'site' AND li.ancestor_id IN (SELECT value FROM json_each(:ids))
), held(asset_id, was, id) AS ({{HELD}}
), still(asset_id, concealed, id) AS ({{STILL}}
), moved(asset_id, id, n, c) AS MATERIALIZED (
  SELECT h.asset_id, h.id,
         (v.asset_id IS NOT NULL) - (h.was IS NOT NULL AND r.asset_id IS NULL),
         COALESCE(v.concealed, 0) - (r.asset_id IS NULL) * COALESCE(h.was, 0)
    FROM held h
    LEFT JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = h.asset_id
    LEFT JOIN visibility_members r ON r.asset_id = h.asset_id AND r.side = 0 AND r.object_id = ''
         AND r.kind = '#' || {{SIDE}}
   WHERE v.concealed IS NOT h.was OR r.asset_id IS NOT NULL
  UNION ALL SELECT asset_id, id, 1, concealed FROM still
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
    UNION ALL {{KEPT}}
    UNION ALL {{SUMMED}}
  ) GROUP BY id, kind, partner)""",
    SITE_REACH=SITE_REACH,
    SIDE=_SIDE,
    FILES=OWED,
    HELD=_held(OWED),
    STILL=_held(THEIRS),
    KEPT=" UNION ALL ".join((_kept_of("a", "b"), _kept_of("b", "a"))),
    SUMMED=" UNION ALL ".join((_summed_of("a", "b"), _summed_of("b", "a"))),
    BESIDE=" UNION ALL ".join(map(_beside, _KINDS)),
    PAIRED=" OR ".join(
        f"bb.kind = '{kind}' AND b.kind IN ({_paired_with(kind)})" for kind in _KINDS
    ),
)
