# SPDX-License-Identifier: AGPL-3.0-or-later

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
    template, kind = (
        (_PEOPLE_BY_KIND, "media_person") if facet == "people" else (_SITES_BY_KIND, "media_site")
    )
    return _column(
        template, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND=kind, CONCEALED=concealed_value(facet) + also
    )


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

BY_KIND_FILLED_LATER: dict[str, str] = {"tags": LINK_WHOLE_NOW, "collections": LINK_WHOLE_NOW}

BY_KIND_MATCHED: dict[str, str] = {
    facet: _named_by_kind(facet, name_holds("fx.name")) for facet in ("people", "sites")
} | {facet: _linked_by_kind(facet, name_holds("fx.name")) for facet in ("tags", "collections")}

BY_KIND_PRESENCE: dict[str, str] = {
    facet: _column(_PRESENCE_BY_KIND, SHOWN=_SHOWN, KIND="media_has_" + facet)
    for facet in ("people", "sites", "tags", "collections")
}
