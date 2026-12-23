# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facet columns over the files carrying any person, or any username: what each stored column
loses under No people and No Sites."""

from __future__ import annotations

from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.repository.asset_facets import (
    _PRESENCE_BY_THING,
    _SHOWN,
    FACET_PRESENCE,
    THING_COLUMN_OF,
    _column,
    _thing_column,
)
from sift.kernel.access.visibility_by_media import LINK_PLACE_WHOLE_NOW, LINK_WHOLE_NOW
from sift.kernel.access.visibility_by_thing import CARRYING, kept, kind_of

#: The columns over the files carrying any person, or any username, by the condition asking for
#: them and facet: what each stored column less them is under No people and No Sites. Read with
#: `:thing` as `ANY_THING`. By folder name apart, and by folder for a viewer shown only some of a
#: name's folders.
CARRYING_COLUMNS: dict[str, dict[str, str]] = {
    asked: {
        facet: _thing_column(thing, facet)
        for facet, column in THING_COLUMN_OF.items()
        if kept(thing, column)
    }
    for asked, thing in CARRYING.items()
}
CARRYING_PRESENCE: dict[str, dict[str, str]] = {
    asked: {
        facet: _column(_PRESENCE_BY_THING, SHOWN=_SHOWN, KIND=kind_of(thing, "has_" + facet))
        for facet in FACET_PRESENCE
        if kept(thing, "has_" + facet)
    }
    for asked, thing in CARRYING.items()
}
#: The files under each folder named, and those of them carrying the dimension.
CARRYING_FOLDERS: dict[str, str] = {
    asked: _column(
        """
SELECT f.object_id AS folder_id, <<FILES>> - COALESCE((SELECT <<SHOWN>>
         FROM <<CARRIED>> c
        WHERE c.user_id = :viewer AND c.kind = '<<KIND>>'
          AND c.object_id = :thing || '/' || f.object_id), 0) AS files
  FROM json_each(:folder_ids) w
  CROSS JOIN <<FOLDERS>> f
    ON f.user_id = :viewer AND f.kind = 'folder' AND f.object_id = w.value
""",
        CARRIED=kept_counts(
            CountsOf.THING,
            *FILES,
            reader=":viewer",
            kind="'<<KIND>>'",
            object_id=":thing || '/' || f.object_id",
        ),
        FOLDERS=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'folder'"),
        FILES=_SHOWN.replace("c.", "f."),
        SHOWN=_SHOWN,
        KIND=kind_of(thing, "folder"),
    )
    for asked, thing in CARRYING.items()
}
#: The files under each folder named, where none carries the dimension.
FOLDERS_COUNTED = _column(
    """
SELECT c.object_id AS folder_id, <<SHOWN>> AS files
  FROM json_each(:folder_ids) w
  CROSS JOIN <<FOLDERS>> c
    ON c.user_id = :viewer AND c.kind = 'folder' AND c.object_id = w.value
""",
    FOLDERS=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'folder'"),
    SHOWN=_SHOWN,
)
#: Whether those counts hold every file.
CARRYING_FILLED: dict[str, str] = {"in": LINK_PLACE_WHOLE_NOW}
CARRYING_WHOLE = LINK_WHOLE_NOW
