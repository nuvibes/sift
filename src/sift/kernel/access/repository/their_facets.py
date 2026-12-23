# SPDX-License-Identifier: AGPL-3.0-or-later
"""The columns of the file wall as anybody but an admin reads them: every list a column reads is
built from the viewer's own files or their own counts, so no read follows a file they are not
shown. An admin's statements are `asset_facets`' own, untouched."""

from __future__ import annotations

import re
from functools import cache

from sift.kernel.access.filter_parts import (
    ASKED_BANDS,
    THEIR_FILES,
    THEIR_KEPT_LOCAL_HERE,
    from_theirs,
)
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.repository.asset_facets import _UNDER, FACETS
from sift.kernel.access.sites import NETWORK_OF, SITE_REACH, concealed_from_above

#: When a box was last asked about one file, read from the file.
_LAST_ASKED_OF = "(SELECT MAX(fxs.scanned_at) FROM stash_box_scans fxs WHERE fxs.asset_id = a.id)"

_OF_THEIRS = " FROM " + THEIR_FILES + " CROSS JOIN "

#: The columns that read a list, for anybody but an admin: the same values, each list built from
#: the viewer's own files (`fv`) or asked of the file, so no read follows a file they are not
#: shown. A term led by `+` is tested on the rows a file's own links found: without it an index
#: on that term may be read through instead, past every file's rows.
#: `test_access_column_scope` holds each to the column an admin reads over the same files.
THEIR_FACETS: dict[str, tuple[str, str]] = {
    "enriched": (
        "\n  LEFT JOIN ("
        "SELECT sb.asset_id, b.slug AS via"
        + _OF_THEIRS
        + "asset_stash_box_matches sb ON sb.asset_id = fv.asset_id"
        " CROSS JOIN stash_boxes b ON b.id = sb.box_id"
        " WHERE fv.user_id = :viewer AND +sb.state = 'applied' AND b.slug IS NOT NULL"
        " UNION SELECT ft.asset_id, 'faces'"
        + _OF_THEIRS
        + "face_tracks ft ON ft.asset_id = fv.asset_id"
        " WHERE fv.user_id = :viewer AND +ft.person_id IS NOT NULL"
        " AND +ft.attribution IN ('matched', 'confirmed')"
        " UNION SELECT ep2.asset_id, 'folder'"
        + _OF_THEIRS
        + "asset_people ep2 ON ep2.asset_id = fv.asset_id"
        " WHERE fv.user_id = :viewer AND +ep2.source = 'folder'"
        " UNION SELECT ea.asset_id, ea.source"
        + _OF_THEIRS
        + "asset_usernames ea ON ea.asset_id = fv.asset_id"
        " WHERE fv.user_id = :viewer"
        " AND +ea.source IN ('folder', 'filename', 'watermark', 'metadata')"
        " UNION SELECT es.asset_id, 'acoustid'"
        + _OF_THEIRS
        + "song_files es ON es.asset_id = fv.asset_id"
        " WHERE fv.user_id = :viewer AND +es.source = 'acoustid'"
        ") fx ON fx.asset_id = a.id",
        "COALESCE(fx.via, 'none')",
    ),
    "enrichment": (
        "",
        "CASE WHEN " + THEIR_KEPT_LOCAL_HERE + " THEN 'local'"
        " WHEN " + _LAST_ASKED_OF + " IS NULL THEN 'never'" + ASKED_BANDS.format(at=_LAST_ASKED_OF),
    ),
    # Each file's Site walked up to its network: the tree of Sites is never read whole.
    "network": (
        "\n  JOIN asset_usernames fxa ON fxa.asset_id = a.id"  # noqa: S608
        "\n  JOIN usernames fxc ON fxc.id = fxa.username_id"
        "\n  JOIN (SELECT id AS root_id, name AS root_name FROM sites) fx"
        " ON fx.root_id = (" + NETWORK_OF.format(site="fxc.site_id") + ")"
        "\n  LEFT JOIN site_user_state fxh ON fxh.site_id = fx.root_id AND fxh.user_id = :viewer",
        "fx.root_id",
    ),
    "pmv": (
        "",
        "CASE WHEN EXISTS (SELECT 1 FROM asset_people fxa"
        " CROSS JOIN people fxp INDEXED BY sqlite_autoindex_people_1 ON fxp.id = fxa.person_id"
        " WHERE fxa.asset_id = a.id AND +fxp.pmv_creator = 1)"
        " THEN 'yes' ELSE 'no' END",
    ),
}


#: A name two rows share is counted from their files. An admin's statement lists each thing's files
#: and asks which are shown. Anybody else's reads the files they are shown once, however many names
#: are shared, and finds each one's things in `twins`: no row of a file they are not shown is read.
#: With no name shared none is read: `EXISTS` asks first, since SQLite does not always stop there.
_SHARED_NAMES = "FROM shared h CROSS JOIN counted s"
_COUNTED_ONCE = ")\nSELECT facet_value, files FROM counted\n"
_TWINS = """),
twins(facet_value, object_id) AS MATERIALIZED (
  SELECT h.facet_value, s.object_id
    FROM counted s CROSS JOIN shared h ON h.facet_value = s.facet_value
)
SELECT facet_value, files FROM counted
"""
_MEMBERS_FIRST = re.compile(
    r"  FROM shared h CROSS JOIN counted s ON s\.facet_value = h\.facet_value\n"
    r"  CROSS JOIN (\w+) m ON m\.(\w+) = s\.object_id\n"
    r"  CROSS JOIN viewer_assets v ON v\.user_id = :viewer AND v\.asset_id = m\.asset_id\n"
    r" WHERE "
)
_THEIR_FILES_ONCE = (
    "  FROM json_each('[0]') lead CROSS JOIN viewer_assets v ON v.user_id = :viewer\n"
    r"  CROSS JOIN \1 m ON m.asset_id = v.asset_id"
    "\n"
    r"  CROSS JOIN twins s ON s.object_id = m.\2"
    "\n WHERE EXISTS (SELECT 1 FROM twins) AND "
)

#: Under one Site or person, `_UNDER` lists every file there is under it: here each file is asked.
_UNDER_ASKED: dict[str, str] = {
    "site": (
        "EXISTS (SELECT 1 FROM asset_usernames tu CROSS JOIN usernames tn ON tn.id = tu.username_id"  # noqa: S608
        " WHERE tu.asset_id = m.asset_id AND +tn.site_id IN"
        " (SELECT tr.site_id FROM (" + SITE_REACH + ") tr WHERE tr.ancestor_id = :thing))"
    ),
    "person": (
        "EXISTS (SELECT 1 FROM asset_people tp"
        " WHERE tp.asset_id = m.asset_id AND tp.person_id = :thing)"
    ),
    "with_people": "EXISTS (SELECT 1 FROM asset_people tc WHERE tc.asset_id = m.asset_id)",
    "with_sites": "EXISTS (SELECT 1 FROM asset_usernames tc WHERE tc.asset_id = m.asset_id)",
}


#: The counts every stored column reads from.
_KEPT = kept_counts(CountsOf.THING, *FILES, reader=":viewer")


def _shared_from_theirs(statement: str) -> str:
    """The count of a name two rows share, read once from the viewer's own files."""
    turned, found = _MEMBERS_FIRST.subn(_THEIR_FILES_ONCE, statement)
    if found != 1 or turned.count(_COUNTED_ONCE) != 1:
        raise ValueError("a shared name's count is no longer written as this module reads it")
    turned = turned.replace(_COUNTED_ONCE, _TWINS)
    for thing, listed in _UNDER.items():
        turned = turned.replace("m.asset_id IN (" + listed + ")", _UNDER_ASKED[thing])
    if "m.asset_id IN (" in turned:
        raise ValueError("a thing's files are no longer listed as this module reads them")
    return turned


@cache
def counts_first(statement: str) -> str:
    """A stored column's statement for anybody but an admin: from their own count rows to the
    thing each names, never from every thing the library holds to a count (`THEIR_FILES` says
    why the one-row list leads)."""
    led = statement.replace(
        f"FROM {_KEPT} c\n",
        f"FROM json_each('[0]') lead CROSS JOIN {_KEPT} c\n",
    )
    if _SHARED_NAMES in led:
        led = _shared_from_theirs(led)
    return concealed_from_above(from_theirs(led))


def stored_for(statement: str, *, theirs: bool) -> str:
    """A stored column's statement as an admin reads it, or as anybody else does."""
    return counts_first(statement) if theirs else statement


def facet_of(facet: str, *, theirs: bool) -> tuple[str, str]:
    """What a column joins and groups by: `FACETS`, or for anybody but an admin its form that
    reads no list of the library's (`THEIR_FACETS`)."""
    return THEIR_FACETS.get(facet, FACETS[facet]) if theirs else FACETS[facet]
