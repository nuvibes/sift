# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import TYPE_CHECKING

from sift.kernel.content.user_state import RESUMING

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted

TABLE = "asset_user_state"
KEYS = (("asset_id", "user_id"),)

VIEWED_AT = "last_viewed_at"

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
    "viewed_has_people": (
        "(SELECT vs.asset_id, vs.user_id || '/any' AS viewed_has_people"
        " FROM asset_user_state vs JOIN asset_people vh ON vh.asset_id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL)",
        True,
    ),
    "viewed_filetype": (
        "(SELECT vs.asset_id, vs.user_id || '/' || LOWER(vt.container) AS viewed_filetype"
        " FROM asset_user_state vs JOIN assets vt ON vt.id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL AND vt.container <> '')",
        False,
    ),
    "viewed_site": (
        "(SELECT vs.asset_id, vs.user_id || '/' || vu.site_id AS viewed_site"
        " FROM asset_user_state vs JOIN asset_usernames vn ON vn.asset_id = vs.asset_id"
        " JOIN usernames vu ON vu.id = vn.username_id"
        " WHERE vs.last_viewed_at IS NOT NULL AND vu.site_id IS NOT NULL)",
        True,
    ),
    "viewed_has_sites": (
        "(SELECT vs.asset_id, vs.user_id || '/any' AS viewed_has_sites"
        " FROM asset_user_state vs JOIN asset_usernames vhs ON vhs.asset_id = vs.asset_id"
        " WHERE vs.last_viewed_at IS NOT NULL)",
        True,
    ),
}

PLACE = "viewed_place"
PLACE_SOURCE = (
    "(SELECT vs.asset_id, vs.user_id || '/' || vf.name AS viewed_place"
    " FROM asset_user_state vs JOIN asset_locations vl ON vl.asset_id = vs.asset_id"
    " JOIN folder_ancestry vn ON vn.folder_id = vl.folder_id"
    " JOIN folders vf ON vf.id = vn.ancestor_id<<KEPT>> WHERE vs.last_viewed_at IS NOT NULL)",
    "vs.asset_id",
)

VIEWED_FILE_KINDS = ("viewed_filetype", "viewed_site", "viewed_has_sites")

VIEWED_KINDS = ("viewed_media", PLACE, *(kind for kind in _SOURCES if kind != "viewed_media"))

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
    from sift.kernel.access.visibility_kinds import Counted

    return tuple(
        Counted(kind, source, kind, TABLE, keys=KEYS, distinct=distinct)
        for kind, (source, distinct) in _SOURCES.items()
    )
