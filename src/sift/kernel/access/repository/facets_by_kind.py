# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facet columns under some kinds of file alone, off the counts kept per kind."""

from __future__ import annotations

from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.repository.asset_facets import (
    _KEYED_BY_KIND,
    _PEOPLE_BY_KIND,
    _SHOWN,
    _SITES_BY_KIND,
    _STORED_NAMED,
    _column,
    concealed_value,
    name_holds,
)
from sift.kernel.access.visibility_by_media import LINK_WHOLE_NOW
from sift.kernel.sql_splice import splice

# A column under some kinds of file, off the counts kept per kind: each kind's rows a range of its
# own (`kind/value`), summed by value, since a file is of one kind.
_BY_KIND = splice(
    """
WITH c(value, permitted, concealed) AS (
  SELECT substr(c.object_id, length(k.value) + 2), c.permitted, c.concealed
    FROM json_each(:kinds) k
    CROSS JOIN {{KEPT}} c
      ON c.user_id = :viewer AND c.kind = '<<KIND>>'
     AND c.object_id > k.value || '/' AND c.object_id < k.value || '0'
),
summed(value, files) AS (
  SELECT value, SUM(<<SHOWN>>) FROM c GROUP BY value
)
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'<<KIND>>'"),
)

# How many files of some kinds carry any person, for the people column's Has row.
_PRESENCE_BY_KIND = splice(
    """
SELECT COALESCE(SUM(<<SHOWN>>), 0) AS files
  FROM json_each(:kinds) k
  CROSS JOIN {{KEPT}} c
    ON c.user_id = :viewer AND c.kind = '<<KIND>>' AND c.object_id = k.value
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'<<KIND>>'"),
)


def _named_by_kind(facet: str, also: str = "") -> str:
    """The people or Sites column kept per kind, `also` beside its concealed clause."""
    template, kind = (
        (_PEOPLE_BY_KIND, "media_person") if facet == "people" else (_SITES_BY_KIND, "media_site")
    )
    return _column(
        template, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND=kind, CONCEALED=concealed_value(facet) + also
    )


# The named columns under some kinds of file, a name two rows share counted once as
# `_NAMED_COLUMN` counts it, from those rows' memberships of the kinds.
_NAMED_BY_KIND = """<<BY_KIND>>,
named(facet_value, object_id, files) AS (
  SELECT fx.name, fx.id, s.files
    FROM summed s
    JOIN <<TABLE>> fx ON fx.id = s.value
    LEFT JOIN <<HIDING>> fxh ON fxh.<<KEY>> = fx.id AND fxh.user_id = :viewer
   WHERE s.files > 0<<CONCEALED>>
),
counted(facet_value, object_id, files) AS (
  SELECT facet_value, object_id, files FROM named
   WHERE facet_value IS NOT NULL AND facet_value <> ''
),
shared(facet_value) AS (
  SELECT facet_value FROM counted GROUP BY facet_value HAVING COUNT(*) > 1
)
SELECT facet_value, files FROM counted
 WHERE facet_value NOT IN (SELECT facet_value FROM shared)
UNION ALL
SELECT s.facet_value, COUNT(DISTINCT m.asset_id)
  FROM shared h CROSS JOIN counted s ON s.facet_value = h.facet_value
  CROSS JOIN <<MEMBERS>> m ON m.<<KEY>> = s.object_id
  CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = m.asset_id
 WHERE (:reveal = 1 OR v.concealed = 0) AND (:hidden_only = 0 OR v.concealed = 1)
   AND EXISTS (SELECT 1 FROM assets ka WHERE ka.id = m.asset_id
                AND ka.media_type IN (SELECT value FROM json_each(:kinds)))
 GROUP BY s.facet_value
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
"""


def _linked_by_kind(facet: str, also: str = "") -> str:
    """The tags or collections column kept per kind, `also` beside its concealed clause."""
    kind, table, hiding, key, members = _STORED_NAMED[facet]
    return _column(
        _NAMED_BY_KIND,
        BY_KIND=_BY_KIND,
        SHOWN=_SHOWN,
        KIND="media_" + kind,
        TABLE=table,
        HIDING=hiding,
        KEY=key,
        MEMBERS=members,
        CONCEALED=concealed_value(facet) + also,
    )


#: The columns kept per kind of file, by facet: a question of kinds alone reads them once whole.
BY_KIND_COLUMNS: dict[str, str] = {
    "people": _named_by_kind("people"),
    "in": _column(_KEYED_BY_KIND, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND="media_place"),
    "filetype": _column(_KEYED_BY_KIND, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND="media_filetype"),
    "sites": _named_by_kind("sites"),
    **{
        facet: _column(_KEYED_BY_KIND, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND="media_" + facet)
        for facet in ("vcodec", "resolution", "size")
    },
    "tags": _linked_by_kind("tags"),
    "collections": _linked_by_kind("collections"),
}

#: The marker of a column kept per kind in another set than the one it is stored whole with.
BY_KIND_FILLED_LATER: dict[str, str] = {"tags": LINK_WHOLE_NOW, "collections": LINK_WHOLE_NOW}

#: The searched columns kept per kind, kept to the names holding `:match`.
BY_KIND_MATCHED: dict[str, str] = {
    facet: _named_by_kind(facet, name_holds("fx.name")) for facet in ("people", "sites")
} | {facet: _linked_by_kind(facet, name_holds("fx.name")) for facet in ("tags", "collections")}

#: The Has row of a column kept per kind, by facet.
BY_KIND_PRESENCE: dict[str, str] = {
    facet: _column(_PRESENCE_BY_KIND, SHOWN=_SHOWN, KIND="media_has_" + facet)
    for facet in ("people", "sites", "tags", "collections")
}
