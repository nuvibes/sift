# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel's counts of what each user has viewed, so a column under `viewed` reads stored
rows rather than every file the user opened.

A count's value leads with the id of the user who viewed (`user/value`), so the counts kept for a
viewer are read as one range of their own. The counts are kept per user who may see the file, like
every other kind; a viewer reads only the range of their own views. A file is part of a user's
views while `last_viewed_at` is set; the files `opened` also takes in by their resume point alone
are not counted here but read with the column (`HELD`), as the resume rule binds a setting.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sift.kernel.content.user_state import RESUMING

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted

#: The table a user's views are kept in, and its key.
TABLE = "asset_user_state"
KEYS = (("asset_id", "user_id"),)

#: The column a view sets, whose being set or not is all a count reads of it.
VIEWED_AT = "last_viewed_at"

# Each kind's memberships: the viewing user's id, then the thing counted.
_SOURCES = {
    "viewed_media": (
        "(SELECT vs.asset_id, vs.user_id || '/' || va.media_type AS viewed_media"
        " FROM asset_user_state vs JOIN assets va ON va.id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL)",
        False,
    ),
    "viewed_person": (
        "(SELECT vs.asset_id, vs.user_id || '/' || vp.person_id AS viewed_person"
        " FROM asset_user_state vs JOIN asset_people vp ON vp.asset_id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL)",
        False,
    ),
    # The viewed files carrying any person, for the people column's Has row.
    "viewed_has_people": (
        "(SELECT vs.asset_id, vs.user_id || '/any' AS viewed_has_people"
        " FROM asset_user_state vs JOIN asset_people vh ON vh.asset_id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL)",
        True,
    ),
    # A type lowered, never empty, as the `filetype` column reads it.
    "viewed_filetype": (
        "(SELECT vs.asset_id, vs.user_id || '/' || LOWER(vt.container) AS viewed_filetype"
        " FROM asset_user_state vs JOIN assets vt ON vt.id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL AND vt.container <> '')",
        False,
    ),
    # A Site by id, a file once under it however many of its usernames are filed there.
    "viewed_site": (
        "(SELECT vs.asset_id, vs.user_id || '/' || vu.site_id AS viewed_site"
        " FROM asset_user_state vs JOIN asset_usernames vn ON vn.asset_id = vs.asset_id"
        " JOIN usernames vu ON vu.id = vn.username_id"
        " WHERE vs.last_viewed_at IS NOT NULL AND vu.site_id IS NOT NULL)",
        True,
    ),
    # The viewed files filed under any username, for the Sites column's Has row.
    "viewed_has_sites": (
        "(SELECT vs.asset_id, vs.user_id || '/any' AS viewed_has_sites"
        " FROM asset_user_state vs JOIN asset_usernames vhs ON vhs.asset_id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL)",
        True,
    ),
}

#: As `place`, filled with it (`visibility_by_media.BY_COLUMN`).
PLACE = "viewed_place"
PLACE_SOURCE = (
    "(SELECT vs.asset_id, vs.user_id || '/' || vf.name AS viewed_place"
    " FROM asset_user_state vs JOIN asset_locations vl ON vl.asset_id = vs.asset_id"
    " JOIN folder_ancestry vn ON vn.folder_id = vl.folder_id"
    " JOIN folders vf ON vf.id = vn.ancestor_id<<KEPT>> WHERE vs.last_viewed_at IS NOT NULL)",
    "vs.asset_id",
)

#: The kinds the version 23 step added.
VIEWED_FILE_KINDS = ("viewed_filetype", "viewed_site", "viewed_has_sites")

#: The kinds the version 22 step added.
VIEWED_KINDS = ("viewed_media", PLACE, *(kind for kind in _SOURCES if kind != "viewed_media"))

#: The files `opened` takes in by their resume point alone, for one viewer, read off `ix_aus_held`.
#: `hs`, `ha` and `hv` are the state, the file and the verdict; a column joins its own table
#: between the two halves.
HELD_FROM = (
    " FROM asset_user_state hs INDEXED BY ix_aus_held"
    " CROSS JOIN assets ha ON ha.id = hs.asset_id"
    " CROSS JOIN viewer_assets hv ON hv.user_id = hs.user_id AND hv.asset_id = hs.asset_id"
)
HELD_WHERE = (
    " WHERE hs.user_id = :viewer AND hs.last_viewed_at IS NULL AND hs.resume_ms IS NOT NULL"
    " AND "
    + RESUMING.format(duration="ha.duration_ms", position="hs.resume_ms", minimum=":resume_min_ms")
)


def kinds() -> tuple[Counted, ...]:
    """The kinds but `PLACE`, each kept on `asset_user_state`."""
    from sift.kernel.access.visibility_kinds import Counted

    return tuple(
        Counted(kind, source, kind, TABLE, keys=KEYS, distinct=distinct)
        for kind, (source, distinct) in _SOURCES.items()
    )
