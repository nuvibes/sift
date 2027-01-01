# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from functools import cache

from sift.kernel.access.filter_parts import (
    ASKED_BANDS,
    THEIR_FILES,
    THEIR_KEPT_LOCAL_HERE,
    from_theirs,
)
from sift.kernel.access.kept_counts import KEPT_READ
from sift.kernel.access.repository.asset_facets import _UNDER, FACETS
from sift.kernel.access.sites import NETWORK_OF, SITE_REACH, concealed_from_above

_LAST_ASKED_OF = "(SELECT MAX(fxs.scanned_at) FROM stash_box_scans fxs WHERE fxs.asset_id = a.id)"


def _enriched_among(files: str, file: str, whose: str) -> tuple[str, str]:
    return (
        "\n  LEFT JOIN ("  # noqa: S608
        f"SELECT sb.asset_id, b.slug AS via FROM {files}"
        f" CROSS JOIN asset_stash_box_matches sb ON sb.asset_id = {file}"
        " CROSS JOIN stash_boxes b ON b.id = sb.box_id"
        f" WHERE {whose}+sb.state = 'applied' AND b.slug IS NOT NULL"
        f" UNION SELECT ft.asset_id, 'faces' FROM {files}"
        f" CROSS JOIN face_tracks ft ON ft.asset_id = {file}"
        f" WHERE {whose}+ft.person_id IS NOT NULL AND +ft.attribution IN ('matched', 'confirmed')"
        f" UNION SELECT ep2.asset_id, 'folder' FROM {files}"
        f" CROSS JOIN asset_people ep2 ON ep2.asset_id = {file}"
        f" WHERE {whose}+ep2.source = 'folder'"
        f" UNION SELECT ea.asset_id, ea.source FROM {files}"
        f" CROSS JOIN asset_usernames ea ON ea.asset_id = {file}"
        f" WHERE {whose}+ea.source IN ('folder', 'filename', 'watermark', 'metadata')"
        f" UNION SELECT es.asset_id, 'acoustid' FROM {files}"
        f" CROSS JOIN song_files es ON es.asset_id = {file}"
        f" WHERE {whose}+es.source = 'acoustid'"
        ") fx ON fx.asset_id = a.id",
        "COALESCE(fx.via, 'none')",
    )


WALKED_FACETS: dict[str, tuple[str, str]] = {"enriched": _enriched_among("kept fk", "fk.id", "")}

THEIR_FACETS: dict[str, tuple[str, str]] = {
    "enriched": _enriched_among(THEIR_FILES, "fv.asset_id", "fv.user_id = :viewer AND "),
    "enrichment": (
        "",
        "CASE WHEN " + THEIR_KEPT_LOCAL_HERE + " THEN 'local'"
        " WHEN " + _LAST_ASKED_OF + " IS NULL THEN 'never'" + ASKED_BANDS.format(at=_LAST_ASKED_OF),
    ),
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


_COUNTS_AT = re.compile(f"FROM ({KEPT_READ}) c\n", re.S)


def _shared_from_theirs(statement: str) -> str:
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
    led = _COUNTS_AT.sub(r"FROM json_each('[0]') lead CROSS JOIN \1 c\n", statement)
    if _SHARED_NAMES in led:
        led = _shared_from_theirs(led)
    return concealed_from_above(from_theirs(led))


def walked_facet(facet: str, *, theirs: bool) -> tuple[str, str]:
    return WALKED_FACETS.get(facet) or facet_of(facet, theirs=theirs)


def stored_for(statement: str, *, theirs: bool) -> str:
    return counts_first(statement) if theirs else statement


def facet_of(facet: str, *, theirs: bool) -> tuple[str, str]:
    return THEIR_FACETS.get(facet, FACETS[facet]) if theirs else FACETS[facet]
