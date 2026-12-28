# SPDX-License-Identifier: AGPL-3.0-or-later
"""Filtering a wall of things (people, Sites, tags, collections, photo sets, songs) by its own rows.

A repeated key is OR within a facet and different keys AND across them. Named parameters rather than
`q=`, because the query language's words are the file's. Safe as the file filter is: fixed `narrow`
templates, every value bound, one conjunct under fixed permission rules.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from sift.kernel.access.filter_parts import (
    AGE_YEARS,
    ASKED_BANDS,
    HEIGHT_BAND,
    ConstraintError,
    guest_shelf,
)
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.merging import not_going
from sift.kernel.access.sites import SITE_CONCEALED, SITE_REACH
from sift.kernel.access.viewer import Viewer, reveals_existence
from sift.kernel.content.library import MAX_NAME_LENGTH
from sift.kernel.when import day_bounds


@dataclass(frozen=True, slots=True)
class EntityFacet:
    """One dimension of a wall of things, declared once so a row counts the set it selects.

    `value` is grouped by and sent back as the filter. `narrow` binds one array at `{}`, separately,
    because a multi-valued dimension cannot be read off the row. `label` names a value that is an
    ID.
    """

    value: str
    narrow: str
    joins: str = ""
    label: str | None = None
    #: Values are codes the client names (a country), so its box sends the codes it matched.
    coded: bool = False

    def __post_init__(self) -> None:
        if self.narrow.count("{}") != 1:
            raise ConstraintError("a narrowing binds exactly one array of values")


# `noqa: S608` below: a column or table named at the call site is spliced, never a value.
def _word(column: str, *, coded: bool = False) -> EntityFacet:
    """A stash-box word, folded so `BLONDE` from a box and `Blonde` typed in are one row."""
    return EntityFacet(
        value=f"UPPER({column})",
        narrow=f"UPPER({column}) IN (SELECT UPPER(value) FROM json_each({{}}))",  # noqa: S608
        coded=coded,
    )


def _number(column: str) -> EntityFacet:
    """A year, compared as text because an address carries every value as a word."""
    return EntityFacet(
        value=f"CAST({column} AS TEXT)",
        narrow=f"CAST({column} AS TEXT) IN (SELECT value FROM json_each({{}}))",  # noqa: S608
    )


def _band(expression: str) -> EntityFacet:
    """A number in bands; the band is both the group and the match."""
    return EntityFacet(
        value=expression,
        narrow=f"({expression}) IN (SELECT value FROM json_each({{}}))",  # noqa: S608
    )


def _age(expression: str) -> EntityFacet:
    """An age, picked as one (`27`) or as a span an older address carries (`25-29`, `50+`)."""
    age = f"CAST({expression} AS INTEGER)"
    return EntityFacet(
        value=expression,
        narrow=(
            "EXISTS (SELECT 1 FROM json_each({}) nv WHERE"  # noqa: S608
            f" ({expression}) = nv.value"
            " OR (nv.value GLOB '[0-9]*-[0-9]*' AND " + age + " BETWEEN"
            " CAST(substr(nv.value, 1, instr(nv.value, '-') - 1) AS INTEGER)"
            " AND CAST(substr(nv.value, instr(nv.value, '-') + 1) AS INTEGER))"
            " OR (nv.value GLOB '[0-9]*+' AND " + age + " >="
            " CAST(rtrim(nv.value, '+') AS INTEGER)))"
        ),
    )


def _presence(condition: str) -> EntityFacet:
    """A yes-or-no dimension as `yes` and `no`, so either or both can be picked like any facet."""
    value = f"CASE WHEN {condition} THEN 'yes' ELSE 'no' END"
    return EntityFacet(value=value, narrow=value + " IN (SELECT value FROM json_each({}))")  # noqa: S608


_KEPT_TAGS = kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'tag'")


def tag_seen(tag: str, held: str) -> str:
    """Whether this viewer is shown the tag whose id is `tag`, as the Tags wall lists it: an admin
    every tag, anybody else one on a file they may see; and none they put in Hidden while it is
    shut. `held` prefixes the lookups' aliases. Binds `:viewer`, `:is_admin`, `:reveal` and
    `:reveal_named` (`tag_seen_binds`)."""
    return (
        f"((:is_admin = 1 OR {tag} IN (SELECT {held}c.object_id"  # noqa: S608
        f" FROM {_KEPT_TAGS} {held}c WHERE {held}c.user_id = :viewer"
        f" AND {held}c.kind = 'tag'"
        f" AND {held}c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE {held}c.concealed END > 0))"
        f" AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM tag_user_state {held}"
        f" WHERE {held}.tag_id = {tag} AND {held}.user_id = :viewer AND {held}.hidden = 1)))"
    )


def tag_seen_binds(viewer: Viewer | None) -> dict[str, object]:
    """What `tag_seen` binds for this viewer; no viewer is an admin's read."""
    if viewer is None:
        return {"viewer": None, "is_admin": 1, "reveal": 1, "reveal_named": 1}
    return {
        "viewer": viewer.id,
        "is_admin": int(viewer.is_admin),
        "reveal": int(reveals_existence(viewer)),
        "reveal_named": int(viewer.show_hidden),
    }


def _own_tags(table: str, key: str, alias: str) -> EntityFacet:
    """The tags on the thing itself by ID, led by `any` and `none`. A tag hidden from this viewer
    neither counts nor makes the thing tagged: a name with a count is what concealment withholds."""

    def tagged(link: str) -> str:
        return (
            f"EXISTS (SELECT 1 FROM {table} {link} WHERE {link}.{key} = {alias}.id"  # noqa: S608
            f" AND {tag_seen(link + '.tag_id', link + 'h')})"
        )

    return EntityFacet(
        # Each thing twice: once per tag, and once more as `any` or `none`.
        value=f"CASE WHEN fxk.k = 1 THEN fxt.id WHEN {tagged('fxa')} THEN 'any' ELSE 'none' END",
        label="fxt.name",
        joins=(
            "\n  JOIN (SELECT 1 AS k UNION ALL SELECT 0) fxk"
            f"\n  LEFT JOIN {table} fxjt ON fxk.k = 1 AND fxjt.{key} = {alias}.id"
            "\n  LEFT JOIN tags fxt ON fxt.id = fxjt.tag_id AND " + tag_seen("fxt.id", "fxth")
        ),
        narrow=(
            "EXISTS (SELECT 1 FROM json_each({}) nv WHERE"  # noqa: S608
            f" (nv.value = 'any' AND {tagged('nta')})"
            f" OR (nv.value = 'none' AND NOT {tagged('ntn')})"
            f" OR EXISTS (SELECT 1 FROM {table} nt WHERE nt.{key} = {alias}.id"
            " AND nt.tag_id = nv.value))"
        ),
    )


_KEPT_USERNAMES = kept_counts(
    CountsOf.THING, *FILES, reader=":viewer", kind="'username'", object_id="fxu.id"
)


def _usernames(column: str, alias: str) -> EntityFacet:
    """Whether the thing has a username this viewer is shown: one on a file they may see, under a
    Site the vault is not holding back. Binds what `tag_seen` binds."""
    return _presence(
        f"EXISTS (SELECT 1 FROM usernames fxu WHERE fxu.{column} = {alias}.id"  # noqa: S608
        " AND (:reveal_named = 1 OR NOT " + SITE_CONCEALED.format(site="fxu.site_id") + ")"  # noqa: S608
        f" AND (:is_admin = 1 OR EXISTS (SELECT 1 FROM {_KEPT_USERNAMES} fxue"
        " WHERE fxue.user_id = :viewer AND fxue.kind = 'username' AND fxue.object_id = fxu.id"
        " AND fxue.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE fxue.concealed END > 0)))"
    )


def _favorite(table: str, key: str, alias: str) -> EntityFacet:
    """Whether this viewer hearted the thing; another User's heart is theirs."""
    return _presence(
        f"EXISTS (SELECT 1 FROM {table} fxf WHERE fxf.{key} = {alias}.id"  # noqa: S608
        " AND fxf.user_id = :viewer AND fxf.favorite = 1)"
    )


def _rating(table: str, key: str, alias: str) -> EntityFacet:
    """This viewer's stars, one row per rating given and `none` for the rest, as the file wall's
    Rating column."""
    return EntityFacet(
        value="COALESCE(CAST(fxr.rating AS TEXT), 'none')",
        joins=f"\n  LEFT JOIN {table} fxr ON fxr.{key} = {alias}.id AND fxr.user_id = :viewer",
        narrow=(
            f"COALESCE((SELECT CAST(nr.rating AS TEXT) FROM {table} nr"  # noqa: S608
            f" WHERE nr.{key} = {alias}.id AND nr.user_id = :viewer), 'none')"
            " IN (SELECT value FROM json_each({}))"
        ),
    )


def _opinions(table: str, key: str, alias: str) -> dict[str, EntityFacet]:
    """The two columns every wall shares with the file wall, read from the viewer's own row."""
    return {"rating": _rating(table, key, alias), "fav": _favorite(table, key, alias)}


def _linked(table: str, key: str, alias: str) -> EntityFacet:
    """Whether a stash-box is attached; its link tables exist on every install."""
    return _presence(f"EXISTS (SELECT 1 FROM {table} fxl WHERE fxl.{key} = {alias}.id)")  # noqa: S608


#: The bound name of the disagreeing ids, one spelling for the count and the filter.
DISAGREEING = "disagreeing"

#: The one facet whose values are NOT in the database. See `_disagrees`.
DISAGREES = "disagrees"


def _asked(table: str, key: str, alias: str) -> EntityFacet:
    """When a box was last read for this row, in the file wall's bands. No `never` or `local`:
    a row no box knows has no link to date, and nothing keeps a row from the boxes."""

    def band(link: str) -> str:
        return (
            f"(SELECT CASE WHEN MAX({link}.fetched_at) IS NULL THEN NULL"  # noqa: S608
            + ASKED_BANDS.format(at=f"MAX({link}.fetched_at)")
            + f" FROM {table} {link} WHERE {link}.{key} = {alias}.id)"
        )

    narrow = band("nk") + " IN (SELECT value FROM json_each({}))"  # noqa: S608
    return EntityFacet(value=band("fxk"), narrow=narrow)


def _disagrees(alias: str) -> EntityFacet:
    """Whether a linked stash-box disagrees with this record.

    A list of ids bound in, because the rule is applied in Python by the slice owning the record
    (`DisagreementSeam.subjects_with_disagreements`), and a SQL copy could drift. Worked out only
    when `asks_disagreements` says so.
    """
    return _presence(f"{alias}.id IN (SELECT value FROM json_each(:{DISAGREEING}))")  # noqa: S608


def _enriched_by_box(table: str, key: str, alias: str) -> EntityFacet:
    """Which boxes have written to this row, or `none`.

    `linked` stays declared so an old address still filters. `none` is a value here, because the
    rows no box knows are worth a list; a box with no slug reads NULL and is left out.
    """
    return EntityFacet(
        value=f"CASE WHEN fxe.{key} IS NULL THEN 'none' ELSE fxeb.slug END",
        joins=(
            f"\n  LEFT JOIN {table} fxe ON fxe.{key} = {alias}.id"
            "\n  LEFT JOIN stash_boxes fxeb ON fxeb.id = fxe.box_id"
        ),
        # From the picked values outwards, so the array is named once.
        narrow=(
            "EXISTS (SELECT 1 FROM json_each({}) nv WHERE"  # noqa: S608
            f" (nv.value = 'none' AND NOT EXISTS"
            f" (SELECT 1 FROM {table} nx WHERE nx.{key} = {alias}.id))"
            f" OR EXISTS (SELECT 1 FROM {table} ne"
            f" JOIN stash_boxes nb ON nb.id = ne.box_id"
            f" WHERE ne.{key} = {alias}.id AND nb.slug = nv.value))"
        ),
    )


def _created_by(alias: str, *, boxes: bool = True) -> EntityFacet:
    """Who made this row: a stash-box by slug, Sift by the task that made it (`sift` before tasks
    were recorded, and still every row Sift made), or the user asking (`me`). Another user's rows
    read NULL and drop out: naming them would publish who made what."""
    by_box = " ELSE fxcb.slug END" if boxes else " END"
    box_join = f"\n  LEFT JOIN stash_boxes fxcb ON fxcb.id = {alias}.created_by_box_id"
    box_match = (
        f" OR EXISTS (SELECT 1 FROM stash_boxes ncb WHERE ncb.id = {alias}.created_by_box_id"  # noqa: S608
        " AND ncb.slug = nv.value)"
    )
    return EntityFacet(
        # A Stash library's unattached person, Site or tag keeps its own row
        # (`vocabulary.VIA_STASH_UNATTACHED`), which the via split gives it whoever made it.
        value=(
            f"CASE WHEN {alias}.created_by_via = 'stash_unattached' THEN 'stash_unattached'"
            f" WHEN {alias}.created_by_kind = 'sift' THEN COALESCE({alias}.created_by_via, 'sift')"
            f" WHEN {alias}.created_by_user_id = :viewer THEN 'me'" + by_box
        ),
        joins=box_join if boxes else "",
        narrow=(
            "EXISTS (SELECT 1 FROM json_each({}) nv WHERE"  # noqa: S608
            f" (nv.value = 'stash_unattached' AND {alias}.created_by_via = 'stash_unattached')"
            f" OR (nv.value = 'sift' AND {alias}.created_by_kind = 'sift'"
            f" AND {alias}.created_by_via IS NOT 'stash_unattached')"
            f" OR ({alias}.created_by_kind = 'sift' AND {alias}.created_by_via = nv.value)"
            f" OR (nv.value = 'me' AND {alias}.created_by_user_id = :viewer)"
            + (box_match if boxes else "")
            + ")"
        ),
    )


def _cover(alias: str) -> EntityFacet:
    """Whether the row has a picture this viewer would be shown, by the wall's own cover verdict."""
    return _presence(
        f"{alias}.cover_upload_id IS NOT NULL"  # noqa: S608
        " OR EXISTS (SELECT 1 FROM viewer_assets fxcv"
        f" WHERE fxcv.asset_id = {alias}.cover_asset_id"
        " AND fxcv.user_id = :viewer AND (:reveal_named = 1 OR fxcv.concealed = 0))"
    )


#: The value of Whose naming the collections guests made for themselves. Picked by an admin, it is
#: also what puts them on the wall at all (`asks_guest_shelves`); nobody else is ever shown one.
GUEST_SHELVES = "guests"


def _whose(alias: str) -> EntityFacet:
    """Whose a collection is: this viewer's (`yes`), a guest's own (`guests`), or neither (`no`)."""
    value = (
        f"CASE WHEN {alias}.owner_id = :viewer THEN 'yes'"
        f" WHEN {guest_shelf(alias + '.id')} THEN '{GUEST_SHELVES}' ELSE 'no' END"
    )
    return EntityFacet(value=value, narrow=value + " IN (SELECT value FROM json_each({}))")  # noqa: S608


def asks_guest_shelves(narrowing: EntityNarrowing, viewer: Viewer) -> bool:
    """Whether an admin asked the Collections wall for the collections guests made themselves."""
    return viewer.is_admin and any(
        key == "mine" and GUEST_SHELVES in values for key, values in narrowing.picks
    )


def _sharing(object_type: str, alias: str) -> EntityFacet:
    """What has been shared and held back. Admin only, because it describes other users' decisions;
    a thing can be under both."""
    decided = "CASE fxg.effect WHEN 'share' THEN 'shared' ELSE 'restricted' END"
    return EntityFacet(
        value=decided,
        joins=(
            f"\n  JOIN acl_grants fxg ON fxg.object_type = '{object_type}'"
            f" AND fxg.object_id = {alias}.id AND fxg.effect IN ('share', 'restrict')"
        ),
        narrow=(
            f"EXISTS (SELECT 1 FROM acl_grants ng WHERE ng.object_type = '{object_type}'"  # noqa: S608
            f" AND ng.object_id = {alias}.id"
            " AND (CASE ng.effect WHEN 'share' THEN 'shared' ELSE 'restricted' END)"
            " IN (SELECT value FROM json_each({})))"
        ),
    )


#: What each Site comes to for each guest, with every network above it: a restrict anywhere beats
#: any share, as the Site's mark reads it (`repository/read_grants.py`).
_SITE_STANDING = (
    "SELECT reach.site_id, MIN(sgr.effect) AS effect FROM (" + SITE_REACH + ") reach"  # noqa: S608
    " JOIN acl_grants sgr ON sgr.object_type = 'site' AND sgr.object_id = reach.ancestor_id"
    " AND sgr.effect IN ('share', 'restrict')"
    " GROUP BY reach.site_id, sgr.subject_user_id"
)


def _site_sharing(alias: str) -> EntityFacet:
    """`_sharing` for a Site, which a network above it can share or hold back."""
    decided = "CASE {}.effect WHEN 'share' THEN 'shared' ELSE 'restricted' END"
    return EntityFacet(
        value=decided.format("fxg"),
        joins=f"\n  JOIN ({_SITE_STANDING}) fxg ON fxg.site_id = {alias}.id",
        narrow=(
            f"{alias}.id IN (SELECT ng.site_id FROM ({_SITE_STANDING}) ng"  # noqa: S608
            f" WHERE ({decided.format('ng')}) IN (SELECT value FROM json_each({{}})))"
        ),
    )


#: Every facet of every wall of things, by noun; `test_facets_match_the_registry.py` holds it to the
#: registry. Each is written in its wall's alias in `repository/entities.py`.
ENTITY_FACETS: dict[str, dict[str, EntityFacet]] = {
    "person": {
        "gender": _word("p.gender"),
        "hair_color": _word("p.hair_color"),
        "eye_color": _word("p.eye_color"),
        "ethnicity": _word("p.ethnicity"),
        # The ISO code; the client names the country in the reader's language.
        "country": _word("p.country", coded=True),
        "breast_type": _word("p.breast_type"),
        "height_cm": _band(HEIGHT_BAND.format(col="p.height_cm")),
        "age": _age(AGE_YEARS.format(col="p.birth_date")),
        "career_start_year": _number("p.career_start_year"),
        # The column refuses NULL, so the two rows add up to the wall.
        "pmv_creator": _presence("p.pmv_creator = 1"),
        "tags": _own_tags("person_tags", "person_id", "p"),
        "linked": _linked("person_stash_box_links", "person_id", "p"),
        "enriched": _enriched_by_box("person_stash_box_links", "person_id", "p"),
        "enrichment": _asked("person_stash_box_links", "person_id", "p"),
        "created": _created_by("p"),
        DISAGREES: _disagrees("p"),
        "cover": _cover("p"),
        "sharing": _sharing("person", "p"),
        "usernames": _usernames("person_id", "p"),
        **_opinions("person_user_state", "person_id", "p"),
    },
    "site": {
        # No `kind` facet: nothing fills it. `parent` is the network, by id with its name.
        "parent": EntityFacet(
            value="fxp.id",
            label="fxp.name",
            joins=(
                # A network concealed anywhere up its chain is no value (`sites.py`), nor is one
                # being merged away.
                "\n  JOIN sites fxp ON fxp.id = pl.parent_id"
                " AND (:reveal_named = 1 OR NOT " + SITE_CONCEALED.format(site="fxp.id") + ")"
                " AND " + not_going("'site'", "fxp.id")
            ),
            narrow="pl.parent_id IN (SELECT value FROM json_each({}))",
        ),
        "tags": _own_tags("site_tags", "site_id", "pl"),
        "linked": _linked("site_stash_box_links", "site_id", "pl"),
        "enriched": _enriched_by_box("site_stash_box_links", "site_id", "pl"),
        "enrichment": _asked("site_stash_box_links", "site_id", "pl"),
        "created": _created_by("pl"),
        DISAGREES: _disagrees("pl"),
        "usernames": _usernames("site_id", "pl"),
        "cover": _cover("pl"),
        "sharing": _site_sharing("pl"),
        **_opinions("site_user_state", "site_id", "pl"),
    },
    "tag": {
        # The tag this one is filed under; a hidden parent is no value.
        "parent": EntityFacet(
            value="fxp.id",
            label="fxp.name",
            joins=(
                "\n  JOIN tags fxp ON fxp.id = t.parent_id"
                " AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM tag_user_state fxph"
                " WHERE fxph.tag_id = fxp.id AND fxph.user_id = :viewer AND fxph.hidden = 1))"
            ),
            narrow="t.parent_id IN (SELECT value FROM json_each({}))",
        ),
        "category": _word("t.category"),
        "linked": _linked("tag_stash_box_links", "tag_id", "t"),
        "enriched": _enriched_by_box("tag_stash_box_links", "tag_id", "t"),
        "enrichment": _asked("tag_stash_box_links", "tag_id", "t"),
        "created": _created_by("t"),
        DISAGREES: _disagrees("t"),
        "cover": _cover("t"),
        "sharing": _sharing("tag", "t"),
        **_opinions("tag_user_state", "tag_id", "t"),
    },
    "collection": {
        "mine": _whose("c"),
        "tags": _own_tags("collection_tags", "collection_id", "c"),
        "cover": _cover("c"),
        "created": _created_by("c", boxes=False),
        "sharing": _sharing("collection", "c"),
        **_opinions("collection_user_state", "collection_id", "c"),
    },
    "photo_set": {
        "tags": _own_tags("photo_set_tags", "photo_set_id", "ps"),
        "cover": _cover("ps"),
        "created": _created_by("ps", boxes=False),
        "sharing": _sharing("photo_set", "ps"),
        **_opinions("photo_set_user_state", "photo_set_id", "ps"),
    },
    # A song's artists by id, which a filter keeps when a name is corrected.
    "song": {
        "artists": EntityFacet(
            value="fxa.id",
            label="fxa.name",
            joins=(
                "\n  JOIN song_artists fxsa ON fxsa.song_id = sg.id"
                "\n  JOIN artists fxa ON fxa.id = fxsa.artist_id"
            ),
            narrow=(
                "EXISTS (SELECT 1 FROM song_artists na WHERE na.song_id = sg.id"
                " AND na.artist_id IN (SELECT value FROM json_each({})))"
            ),
        ),
        "cover": _cover("sg"),
        "created": _created_by("sg", boxes=False),
        "sharing": _sharing("song", "sg"),
        **_opinions("song_user_state", "song_id", "sg"),
    },
}


#: The spans a wall is narrowed by and never counted along, as the file wall's `added:`: the
#: column holding the time, written in the wall's alias.
ENTITY_SPANS: dict[str, dict[str, str]] = {
    "person": {"added": "p.created_at"},
    "site": {"added": "pl.created_at"},
    "tag": {"added": "t.created_at"},
    "collection": {"added": "c.created_at"},
    "photo_set": {"added": "ps.created_at"},
    "song": {"added": "sg.created_at"},
}

#: A day as the calendar writes it; a span is one day, or two joined by `..` with either open.
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

#: What an unreadable span reads as: a range nothing falls in, as the file wall's filter does.
_NO_SPAN = "[1, 0]"


def day_span(text: str) -> str:
    """A span of whole days on the server's clock as `[first second, last second]`, an open end
    as null."""
    start, dots, end = text.strip().partition("..")
    if not dots:
        end = start
    if not (start or end) or any(one and not _DAY.fullmatch(one) for one in (start, end)):
        return _NO_SPAN
    try:
        low = day_bounds(date.fromisoformat(start))[0] if start else None
        high = day_bounds(date.fromisoformat(end))[1] - 1 if end else None
    except ValueError:
        return _NO_SPAN
    return json.dumps([low, high])


def _within(column: str) -> str:
    """A span narrowing: the time falls in any of the bound spans; a row with none falls in none."""
    return (
        "EXISTS (SELECT 1 FROM json_each({}) nv WHERE"  # noqa: S608
        f" {column} >= COALESCE(json_extract(nv.value, '$[0]'), {column})"
        f" AND {column} <= COALESCE(json_extract(nv.value, '$[1]'), {column}))"
    )


def _narrow(subject: str, key: str) -> str:
    """The one template a wall's key narrows by, a counted dimension's or a span's."""
    facet = ENTITY_FACETS[subject].get(key)
    return facet.narrow if facet is not None else _within(ENTITY_SPANS[subject][key])


#: Admin-only facets, as `ADMIN_FACETS` on the wall of files; settling what a box wrote is an
#: admin's act.
ADMIN_ENTITY_FACETS = frozenset({"sharing", DISAGREES})

#: The longest text a facet's box sends: a name's own limit.
ENTITY_MATCH_LENGTH = MAX_NAME_LENGTH


#: The most codes a box may send: more than there are countries.
ENTITY_AMONG_MOST = 300


def entity_askable(
    subject: str,
    facet: str,
    *,
    is_admin: bool,
    match: str | None,
    among: Sequence[str] | None = None,
) -> bool:
    """Whether a wall's facet may be asked: declared, an admin's only for an admin, searched by
    name (`match`) only where its values are named (`label`), and by codes (`among`) only where
    its values are codes, never both at once."""
    declared = ENTITY_FACETS[subject].get(facet)
    if declared is None or (facet in ADMIN_ENTITY_FACETS and not is_admin):
        return False
    if among is not None:
        return match is None and declared.coded and len(among) <= ENTITY_AMONG_MOST
    return match is None or declared.label is not None


@dataclass(frozen=True, slots=True)
class EntityNarrowing:
    """What a wall of things was filtered to. `impossible` matches nothing: an admin-only key asked
    by somebody else must not widen."""

    subject: str
    picks: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: The values a wall was told "not this" about, per facet: a row matching any of them is out.
    refused: tuple[tuple[str, tuple[str, ...]], ...] = ()
    impossible: bool = False
    #: None is "nobody asked", unlike the empty tuple (see `of`).
    disagreeing: tuple[str, ...] | None = None

    @classmethod
    def of(
        cls,
        subject: str,
        picks: Mapping[str, Sequence[str] | None],
        *,
        is_admin: bool = False,
        disagreeing: Sequence[str] | None = None,
    ) -> EntityNarrowing:
        """A filter from a route's parameters, in the facets' declared order so one question is one
        statement. A `disagrees` pick without `disagreeing` is refused; a leading `-` refuses a
        value."""
        facets = ENTITY_FACETS.get(subject)
        if facets is None:
            raise ConstraintError(f"{subject!r} is not a wall of things")
        spans = ENTITY_SPANS[subject]
        chosen: list[tuple[str, tuple[str, ...]]] = []
        refused: list[tuple[str, tuple[str, ...]]] = []
        impossible = False
        for key in (*facets, *spans):
            values = picks.get(key)
            if not values:
                continue
            if key in ADMIN_ENTITY_FACETS and not is_admin:
                impossible = True
                continue
            if key == DISAGREES and disagreeing is None:
                raise ConstraintError("a disagreement pick needs the records that disagree")
            wanted, unwanted = _sides(values, span=key in spans)
            if wanted:
                chosen.append((key, wanted))
            if unwanted:
                refused.append((key, unwanted))
        for key in picks:
            if key not in facets and key not in spans:
                raise ConstraintError(f"{key!r} is not a facet of {subject}")
        return cls(
            subject=subject,
            picks=tuple(chosen),
            refused=tuple(refused),
            impossible=impossible,
            disagreeing=None if disagreeing is None else tuple(disagreeing),
        )

    def predicate(self) -> tuple[str, dict[str, object]]:
        """One SQL conjunct and its values: `1` for no filter, `0` for one that cannot match."""
        if self.impossible:
            return "0", {}
        # Always bound: the facet count reuses this pair, and counting `disagrees` needs it.
        bound: dict[str, object] = {DISAGREEING: json.dumps(list(self.disagreeing or ()))}
        parts: list[str] = []
        for index, (key, values) in enumerate(self.picks):
            name = f"e{index}"
            bound[name] = json.dumps(list(values))
            parts.append("(" + _narrow(self.subject, key).format(f":{name}") + ")")
        for index, (key, values) in enumerate(self.refused):
            name = f"x{index}"
            bound[name] = json.dumps(list(values))
            # COALESCE: a row with no value is not a refused value, and NOT NULL would drop it.
            matched = _narrow(self.subject, key).format(f":{name}")
            parts.append(f"NOT COALESCE(({matched}), 0)")
        if not parts:
            return "1", bound
        return " AND ".join(parts), bound


def _sides(values: Sequence[str], *, span: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """A key's values as (wanted, refused), each once and in order; a span's read as seconds."""
    read = [read_pick(one) for one in values]
    if span:
        read = [(refused, day_span(name)) for refused, name in read]
    wanted = [name for refused, name in read if not refused]
    unwanted = [name for refused, name in read if refused]
    return tuple(sorted(dict.fromkeys(wanted))), tuple(sorted(dict.fromkeys(unwanted)))


def is_refusal(value: str) -> bool:
    """Whether a facet value says "not this" (a leading minus; a lone `-` is a value)."""
    return value.startswith("-") and len(value) > 1


def read_pick(value: str) -> tuple[bool, str]:
    """A facet value as (refused, name). Quotes hold a name as written: `"-raw"` is a name."""
    refused = is_refusal(value)
    name = value[1:] if refused else value
    if len(name) > 1 and name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    return refused, name


def asks_disagreements(picks: Mapping[str, Sequence[str] | None], counting: str = "") -> bool:
    """Whether the disagreeing ids are needed: a wall filtered on them, or the panel counting them.
    Nothing else pays for one enrichment plan per link."""
    return bool(picks.get(DISAGREES)) or counting == DISAGREES


#: The empty narrowing, one object everywhere.
NO_NARROWING = EntityNarrowing(subject="")
