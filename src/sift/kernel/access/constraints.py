# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a query filtered to, in the only form the scoped read will accept.

Applied INSIDE the statement that decides visibility, so totals describe the right set. A filter is
a bounded tree (ALL, ANY, NOT) of fixed templates whose values all bind, so it can only narrow what
the permission rule allowed. A group that resolved to nothing
matches nothing: dropping it would widen the search past a name the viewer may not be told about.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

# Re-exported: the filter's callers import every filtering name from here.
from sift.kernel.access.entity_facets import ADMIN_ENTITY_FACETS as ADMIN_ENTITY_FACETS
from sift.kernel.access.entity_facets import DISAGREEING as DISAGREEING
from sift.kernel.access.entity_facets import DISAGREES as DISAGREES
from sift.kernel.access.entity_facets import ENTITY_FACETS as ENTITY_FACETS
from sift.kernel.access.entity_facets import NO_NARROWING as NO_NARROWING
from sift.kernel.access.entity_facets import EntityFacet as EntityFacet
from sift.kernel.access.entity_facets import EntityNarrowing as EntityNarrowing
from sift.kernel.access.entity_facets import asks_disagreements as asks_disagreements
from sift.kernel.access.entity_facets import is_refusal as is_refusal
from sift.kernel.access.entity_facets import read_pick as read_pick
from sift.kernel.access.filter_parts import AGE_WITHIN as AGE_WITHIN
from sift.kernel.access.filter_parts import AGE_YEARS as AGE_YEARS
from sift.kernel.access.filter_parts import (
    ALIAS_OF_A_PERSON_ON,
    ALIAS_OF_A_SITE_ON,
    ASKED_BANDS,
    FILES_MADE_HERE,
    NOT_LEAVING,
    by_its_id,
    guest_owner,
)
from sift.kernel.access.filter_parts import FILE_MADE_BY as FILE_MADE_BY
from sift.kernel.access.filter_parts import FILES_LEAVING_TASK as FILES_LEAVING_TASK
from sift.kernel.access.filter_parts import HEIGHT_BAND as HEIGHT_BAND
from sift.kernel.access.filter_parts import KEPT_FROM_SWAPS_FILES as KEPT_FROM_SWAPS_FILES
from sift.kernel.access.filter_parts import KEPT_FROM_SWAPS_HERE as KEPT_FROM_SWAPS_HERE
from sift.kernel.access.filter_parts import KEPT_LOCAL_FILES as KEPT_LOCAL_FILES
from sift.kernel.access.filter_parts import KEPT_LOCAL_HERE as KEPT_LOCAL_HERE
from sift.kernel.access.filter_parts import ConstraintError as ConstraintError
from sift.kernel.access.loop_reach import loop_shown
from sift.kernel.access.query_words import MIN_TEXT_TERM as MIN_TEXT_TERM
from sift.kernel.access.query_words import fts_contains as fts_contains
from sift.kernel.access.query_words import fts_match as fts_match
from sift.kernel.access.query_words import fts_patterns
from sift.kernel.access.query_words import like_anywhere as like_anywhere
from sift.kernel.access.shared_files import RESTRICTED_FILES, SHARED_FILE
from sift.kernel.access.sites import SITE_CONCEALED, SITE_REACH
from sift.kernel.access.tag_tree import TAG_REACHES, TAGS_UNDER
from sift.kernel.content.user_state import RESUMING
from sift.kernel.ids import is_id
from sift.kernel.sql_splice import splice

#: What `media_type` may be; anything else is refused.
MEDIA_TYPES = frozenset({"video", "image", "gif"})

#: The stored star range, ten whatever scale is drawn. Bounds outside it are clamped, not refused.
MIN_RATING = 0
MAX_RATING = 10


Group = tuple[str, ...]
Groups = tuple[Group, ...]


class FolderDepth(StrEnum):
    """How far below a named folder `in:` reaches; `DIRECT`, sent by a control, only asks less."""

    #: The named folder and everything beneath it.
    SUBTREE = "subtree"
    #: The named folder itself, and nothing below it.
    DIRECT = "direct"


#: `history.BOX_OF_A_ROW`, not importable here; `test_the_filing_box_is_the_history_box` holds it.
_BOX_OF_THE_ROW = (
    "CASE WHEN link.source = 'stash_box' THEN ("
    " CASE WHEN link.box_id IS NOT NULL THEN ("
    " SELECT b.name FROM stash_boxes b WHERE b.id = link.box_id"
    " ) ELSE ("
    " SELECT CASE WHEN COUNT(*) = 1 THEN MIN(b.name) END"
    " FROM asset_stash_box_matches m"
    " JOIN stash_boxes b ON b.id = m.box_id"
    " WHERE m.asset_id = link.asset_id AND m.state = 'applied'"
    " ) END"
    " ) END"
)
_DAY = " AND unixepoch(link.decided_at, 'unixepoch', 'localtime') / 86400 IS {}"
_ON_DAY = " AND link.source IS {}" + _DAY
_BY_BOX = " AND link.source = 'stash_box'" + _DAY + " AND " + _BOX_OF_THE_ROW + " IS {}"
_FILED = "usernames ac ON ac.id = link.username_id"


# --- the leaves -------------------------------------------------------------------------------

#: Which folder groups a condition names: a list, as any of several folders is one (`_Emitter`).
_IN_THE_FOLDERS = "s.grp IN (SELECT value FROM json_each({}))"

#: A filter's text with the files a delete holds left out.
_LISTED = "({{FILTER}}) AND {{NOT_LEAVING}}"

#: Who may see every file, so the word index may answer them over the whole library.
SEES_EVERY_FILE = "u.id = :viewer AND u.role = 'admin'"

_WORD_COLUMNS = (
    "title",
    "filename",
    "path",
    "tags",
    "people",
    "usernames",
    "collections",
    "sites",
    "music",
)
_LIKE_TERM = "LIKE '%' || trm.value || '%' ESCAPE '\\'"


#: The same for anybody but an admin, who is never told the folders a file sits in: words found
#: there would confirm a folder's name to whoever guessed it.
_TOLD_COLUMNS = tuple(column for column in _WORD_COLUMNS if column != "path")


def _no_column(test: str, columns: Sequence[str] = _WORD_COLUMNS) -> str:
    """No column of `f` passes `test` for `trm`; NULL reads as empty, or it would pass."""
    return " AND ".join(f"COALESCE(f.{column}, '') NOT {test}" for column in columns)


def _words_in(admin_arm: str, asked: str, *tests: tuple[str, str]) -> str:
    """Files holding every term, read from the viewer's own rows unless they see every file."""
    each = "".join(
        f" AND NOT EXISTS (SELECT 1 FROM json_each({terms}) trm"  # noqa: S608
        f" WHERE {_no_column(test, _TOLD_COLUMNS)})"
        for terms, test in tests
    )
    return (
        "a.id IN (SELECT f.asset_id FROM users u CROSS JOIN assets_fts f"  # noqa: S608
        f" WHERE {SEES_EVERY_FILE} AND {admin_arm}"
        " UNION ALL SELECT sv.asset_id FROM users u CROSS JOIN viewer_assets sv"
        " JOIN assets_fts_rows r ON r.asset_id = sv.asset_id"
        " JOIN assets_fts f ON f.rowid = r.fts_rowid"
        f" WHERE u.id = :viewer AND NOT ({SEES_EVERY_FILE}) AND sv.user_id = :viewer"
        f" AND {asked} IS NOT NULL{each})"
    )


def _holds(*columns: str) -> str:
    """Whether one of these passes the pattern in `trm`: `L` and a LIKE body, or `G` and a GLOB."""
    return (
        "("
        + " OR ".join(
            f"CASE substr(trm.value, 1, 1) WHEN 'L' THEN COALESCE({one}, '') LIKE"
            " '%' || substr(trm.value, 2) || '%' ESCAPE '\\'"
            f" ELSE COALESCE({one}, '') GLOB substr(trm.value, 2) END"
            for one in columns
        )
        + ")"
    )


# What a file is found by apart from the names of who is on it and of the Sites it is from.
_HOLDS_BESIDES_NAMES = _holds(
    *(f"f.{column}" for column in _TOLD_COLUMNS if column not in ("people", "sites"))
)
_NOT_AN_ALIAS_HELD = (
    "NOT EXISTS (SELECT 1 FROM json_each({0}) held WHERE held.value = 'A' || al.id)"
)
# The files a held alias can be found on: those the index wrote it to, by the same joins.
_FILES_OF_HELD_ALIASES = (
    "SELECT ap.asset_id FROM json_each({0}) held JOIN "  # noqa: S608
    + ALIAS_OF_A_PERSON_ON
    + " WHERE al.id = substr(held.value, 2) AND substr(held.value, 1, 1) = 'A'"
    " UNION SELECT aa.asset_id FROM json_each({0}) held JOIN "
    + ALIAS_OF_A_SITE_ON
    + " WHERE pa.id = substr(held.value, 2) AND substr(held.value, 1, 1) = 'A'"
)


def _seen(link: str, test: str, *joins: str, admin_from: str = "", theirs: str = "") -> str:
    """Files whose `link` row passes `test`: any for an admin, else only the viewer's own, the test
    tied to each row so no list is built from it over hidden files. `admin_from` is the admin's
    walk where it reads cheaper from the other end; nothing is kept from an admin. `theirs` is
    everybody else's test where the admin's reads what they may not see."""
    alias = link.split()[-1]
    test, theirs = (_numbered(one) for one in (test, theirs or test))
    plain = "".join(f" JOIN {join}" for join in joins)
    # The viewer's own arm reaches each thing by its id, whatever the planner was told of it.
    pinned = by_its_id("".join(f" CROSS JOIN {join}" for join in joins))
    admin = admin_from or link + plain
    return (
        f"a.id IN (SELECT {alias}.asset_id FROM users u CROSS JOIN {admin}"  # noqa: S608
        f" WHERE {SEES_EVERY_FILE} AND {test} UNION ALL SELECT sv.asset_id FROM users u"
        f" CROSS JOIN viewer_assets sv CROSS JOIN {link} ON {alias}.asset_id = sv.asset_id{pinned}"
        f" WHERE u.id = :viewer AND NOT ({SEES_EVERY_FILE}) AND sv.user_id = :viewer"
        f" AND CASE WHEN {alias}.asset_id = sv.asset_id THEN {theirs} END)"
    )


def _numbered(test: str) -> str:
    """Each `{}` of `test` numbered in order, so one value binds every place it is read."""
    numbers = iter(range(test.count("{}")))
    return re.sub(r"\{\}", lambda _: f"{{{next(numbers)}}}", test)


def _bridged(near: str, far: str) -> str:
    """A visible file paired with this row and the named one."""
    return (
        " OR EXISTS (SELECT 1 FROM music_pairs h CROSS JOIN viewer_assets vb"  # noqa: S608
        f" ON vb.user_id = :viewer AND vb.asset_id = h.{far} AND vb.concealed = 0"
        f" CROSS JOIN music_pairs hx ON hx.a_id = MIN(h.{far}, {{2}})"
        f" AND hx.b_id = MAX(h.{far}, {{2}}) WHERE h.{near} = sv.asset_id)"
    )


def _other(pair: str, one: str) -> str:
    """The file a pair holds beside `one`."""
    return f"CASE WHEN {pair}.a_id = {one} THEN {pair}.b_id ELSE {pair}.a_id END"


def _person(test: str) -> str:
    return _seen("asset_people ap", test, "people p ON p.id = ap.person_id")


#: Each presence dimension's link to a file, aliased `pl`, and the kind of thing it names.
PRESENCE_LINKS = {
    "tags": ("asset_tags pl", "tag"),
    "people": ("asset_people pl", "person"),
    "sites": ("asset_usernames pl JOIN usernames pu ON pu.id = pl.username_id", "site"),
    # In a collection the library shares: a guest's own is nobody else's to count.
    "collections": (
        "collection_items pl JOIN collections plc ON plc.id = pl.collection_id"
        " AND NOT " + guest_owner("plc.owner_id"),
        "collection",
    ),
    "photo_sets": ("photo_set_items pl", "photo_set"),
    "songs": ("song_files pl", "song"),
}


def shown_link(dimension: str, file: str) -> str:
    """Whether the file `file` names carries a `dimension` this viewer does not hide."""
    link, kind = PRESENCE_LINKS[dimension]
    hidden = (
        SITE_CONCEALED.format(site="pu.site_id")
        if kind == "site"
        else f"EXISTS (SELECT 1 FROM {kind}_user_state h WHERE h.{kind}_id = pl.{kind}_id"  # noqa: S608
        " AND h.user_id = :viewer AND h.hidden = 1)"
    )
    return f"EXISTS (SELECT 1 FROM {link} WHERE pl.asset_id = {file} AND NOT {hidden})"  # noqa: S608


def only_shown(dimension: str) -> str:
    """Not a file whose every `dimension` this viewer hides; only a concealed file can be one."""
    return (
        "(:reveal_named = 1 OR :reveal = 0 OR a.id NOT IN (SELECT pc.asset_id FROM viewer_assets"  # noqa: S608
        " pc WHERE pc.user_id = :viewer AND pc.concealed = 1 AND NOT"
        f" {shown_link(dimension, 'pc.asset_id')}))"
    )


def _mine(test: str, *, length: bool = False) -> str:
    """Files whose state row for this viewer passes `test`: the rows read once and probed per file,
    not a seek per file. `length` joins the file as `sa` for its duration."""
    joined = " JOIN assets sa ON sa.id = s.asset_id" if length else ""
    return (
        f"a.id IN (SELECT s.asset_id FROM asset_user_state s{joined}"  # noqa: S608
        f" WHERE s.user_id = :viewer AND {test})"
    )


#: Part-way through, by the player's rule, read inside `_mine`.
_RESUMING_HERE = RESUMING.format(
    duration="sa.duration_ms", position="s.resume_ms", minimum=":resume_min_ms"
)


#: When a box was last asked about the file, over every ask, whatever came back.
_LAST_ASKED = "(SELECT MAX(sbs.scanned_at) FROM stash_box_scans sbs WHERE sbs.asset_id = a.id)"

#: The files `enrichment` gives a value other than `never`: kept local, or asked at least once.
_ASKED_OR_LOCAL = (
    "SELECT k.id FROM assets k WHERE k.keep_local = 1 UNION "  # noqa: S608
    + KEPT_LOCAL_FILES
    + " UNION SELECT sbs.asset_id FROM stash_box_scans sbs"
)

#: The filings on every Site in a network, its root's own among them, from the Sites that have one.
IN_A_NETWORK = (
    " FROM (SELECT id FROM sites WHERE parent_id IS NOT NULL"
    " UNION SELECT parent_id FROM sites WHERE parent_id IS NOT NULL) cs"
    " CROSS JOIN usernames cu ON cu.site_id = cs.id"
    " CROSS JOIN asset_usernames cn ON cn.username_id = cu.id"
)

#: The person columns the file wall asks through the people on a file, by word: the column each
#: reads, whose being set is what lets a person give a file a value.
PERSON_COLUMNS = {
    "gender": "gender",
    "hair": "hair_color",
    "eyes": "eye_color",
    "ethnicity": "ethnicity",
    "nationality": "country",
    "breasts": "breast_type",
    "height": "height_cm",
    "age": "birth_date",
    "career": "career_start_year",
}

#: The usernames called `{}`, case aside, that this viewer is told about.
_USERNAMES_CALLED = (
    "SELECT nu.id FROM usernames nu WHERE nu.name = {} COLLATE NOCASE"  # noqa: S608
    " AND (:reveal_named = 1 OR NOT " + SITE_CONCEALED.format(site="nu.site_id") + ")"
)

#: The songs crediting an artist called `{}`, case aside, that this viewer is told about.
_SONGS_CREDITING = (
    "SELECT nsa.song_id FROM artists nar CROSS JOIN song_artists nsa ON nsa.artist_id = nar.id"
    " WHERE nar.name = {} COLLATE NOCASE AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1"
    " FROM song_user_state nsh WHERE nsh.song_id = nsa.song_id AND nsh.user_id = :viewer"
    " AND nsh.hidden = 1))"
)

# Every condition a filter can express, written once; `{}` (or `{0}`, read twice) is the only
# substitution. Membership is `a.id IN (SELECT ...)` so the planner drives the read from the
# members. Every `noqa: S608` splices a constant, never a value.
PREDICATES: dict[str, str] = {
    # A TAG TAKES IN ITS BRANCH: the files carrying it or any tag filed under it (`tag_tree.py`).
    "tags": _seen(
        "asset_tags t",
        "t.tag_id IN (" + TAGS_UNDER + ")",
        theirs=TAG_REACHES.replace("{tag}", "t.tag_id"),
    ),
    "people": _seen("asset_people ap", "ap.person_id IN (SELECT value FROM json_each({}))"),
    # One username by id, for the Files wall's `?username=`; never a query word.
    # Named index: fresh planner statistics made this arm walk the table (round P's ledger gate).
    "usernames": _seen(
        "asset_usernames aa",
        "aa.username_id IN (SELECT value FROM json_each({}))",
        admin_from="asset_usernames aa INDEXED BY ix_asset_usernames_username",
    ),
    # A network reaches its labels' files, by the visibility rules' fragment (`sites.py`).
    "sites": _seen(
        "asset_usernames aa",
        "reach.ancestor_id IN (SELECT value FROM json_each({}))",
        "usernames ac ON ac.id = aa.username_id",
        "(" + SITE_REACH + ") reach ON reach.site_id = ac.site_id",
    ),
    "collections": _seen(
        "collection_items ci", "ci.collection_id IN (SELECT value FROM json_each({}))"
    ),
    "photo_sets": _seen(
        "photo_set_items psi", "psi.photo_set_id IN (SELECT value FROM json_each({}))"
    ),
    "songs": _seen("song_files sf", "sf.song_id IN (SELECT value FROM json_each({}))"),
    # Ids a caller holds with no question to ask instead, filtered inside the resolve.
    "assets": "a.id IN (SELECT value FROM json_each({}))",
    # ONE FILING, as a History line counts it (`history_entity._SITE_FILES`): the source and the
    # local day by `IS`, as NULL is a real value of each. The `_box` arms add which box.
    "filed_under": _seen("asset_usernames link", "ac.site_id = {}" + _ON_DAY, _FILED),
    "filed_under_box": _seen("asset_usernames link", "ac.site_id = {}" + _BY_BOX, _FILED),
    "tagged_with": _seen("asset_tags link", "link.tag_id = {}" + _ON_DAY),
    "tagged_with_box": _seen("asset_tags link", "link.tag_id = {}" + _BY_BOX),
    "named_as": _seen("asset_people link", "link.person_id = {}" + _ON_DAY),
    "named_as_box": _seen("asset_people link", "link.person_id = {}" + _BY_BOX),
    # Matched against the expanded subtree (`in_scope`); any copy inside matches. The admin's walk
    # starts from the folders, so a folder costs its own copies and not the library.
    "folder": _seen(
        "asset_locations l",
        _IN_THE_FOLDERS,
        "in_scope s ON s.folder_id = l.folder_id",
        admin_from="in_scope s CROSS JOIN asset_locations l ON l.folder_id = s.folder_id",
    ),
    # A list built once and probed per file, never a table function run per file. Exact under a
    # NOT only because the column is NOT NULL: over a NULL a bare IN reads NULL. The unary plus
    # keeps a page off the kinds index, which would read every file of a kind to sort them where
    # the order's own index stops at the page; a count reads the kind from it (`_KINDS_LISTED`).
    "media_type": "+a.media_type IN (SELECT value FROM json_each({}))",
    # Per user. An unrated file is in no rating range.
    "rating_min": _mine("s.rating >= {}"),
    "rating_max": _mine("s.rating <= {}"),
    # Per user, as a number: never pressed is nought, and the COALESCE keeps a negation applying.
    "o_count_min": (
        "COALESCE((SELECT s.o_count FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer), 0) >= {}"
    ),
    "o_count_max": (
        "COALESCE((SELECT s.o_count FROM asset_user_state s"
        " WHERE s.asset_id = a.id AND s.user_id = :viewer), 0) <= {}"
    ),
    # The column rather than the row, which a heart alone also writes.
    "rated": _mine("s.rating IS NOT NULL"),
    "viewed": _mine("s.last_viewed_at IS NOT NULL"),
    # Viewed, or holding a place, which a short sitting writes alone. What `viewed:none` negates.
    # The file's length is read only for a row not viewed, which the resuming rule needs it for.
    "opened": _mine(
        "(s.last_viewed_at IS NOT NULL OR EXISTS (SELECT 1 FROM assets sa"  # noqa: S608
        " WHERE sa.id = s.asset_id AND " + _RESUMING_HERE + "))"
    ),
    # Seen through once: watch time counts a minute watched sixty times as an hour.
    "finished": _mine("s.completed_at IS NOT NULL"),
    "started": _mine("s.last_viewed_at IS NOT NULL AND s.completed_at IS NULL"),
    # Part-way through, by the player's `RESUMING`; false for every row while resuming is off.
    "resuming": _mine(_RESUMING_HERE, length=True),
    "favorite": _mine("s.favorite = 1"),
    # A predicate as well as a sort key: the page reads pins on their own (`list_assets`).
    "pinned": _mine("s.pinned = 1"),
    # The files a viewer's own key sorts first (`KEYED_FIRST`): any state row (its view count is
    # never NULL), a nonzero O count, a heart with a history.
    "state_kept": _mine("1"),
    "o_counted": _mine("s.o_count != 0"),
    # A file whose record was edited (`kernel.access.edited`): a row of its own moment.
    "edited_kept": "a.id IN (SELECT e.asset_id FROM asset_edits e)",
    "hearted": (
        "a.id IN (SELECT o.subject_id FROM opinions o WHERE o.user_id = :viewer"
        " AND o.subject_kind = 'asset' AND o.kind = 'favorite' AND o.after = 1)"
    ),
    # By any route, as the tile's mark says it; an admin's question alone.
    "shared": SHARED_FILE,
    "restricted": "a.id IN (" + RESTRICTED_FILES + ")",
    # Presence of a thing this viewer is shown. The negations are the curation queues.
    **{
        f"has_{name}": f"(EXISTS (SELECT 1 FROM {link} WHERE pl.asset_id = a.id)"  # noqa: S608
        f" AND {only_shown(name)})"
        for name, (link, _) in PRESENCE_LINKS.items()
    },
    # No `loops:` value filter: a loop is a piece of the file, not a thing it is in.
    "has_loops": (
        f"EXISTS (SELECT 1 FROM loops lp WHERE lp.asset_id = a.id AND {loop_shown('lp')})"  # noqa: S608
    ),
    # The same files as a list read once, so a read of them costs the Loops, not the library.
    "looped": f"a.id IN (SELECT lp.asset_id FROM loops lp WHERE {loop_shown('lp')})",  # noqa: S608
    # A face nobody named, outside a group somebody set aside: dismissed work must not come back.
    "has_unnamed_face": (
        "EXISTS (SELECT 1 FROM face_tracks ft"
        " JOIN face_piles fp ON fp.id = ft.pile_id AND fp.status = 'open'"
        " WHERE ft.asset_id = a.id AND ft.person_id IS NULL)"
    ),
    # A folder's name filed it under one person, with a face nobody named (`has_unnamed_face`).
    "unnamed_face": _seen("asset_people ufp", "ufp.person_id = {} AND ufp.source = 'folder'")  # noqa: S608
    + (
        " AND EXISTS (SELECT 1 FROM face_tracks ft"
        " JOIN face_piles fp ON fp.id = ft.pile_id AND fp.status = 'open'"
        " WHERE ft.asset_id = a.id AND ft.person_id IS NULL)"
    ),
    # What the Importing pane counts as given up on, standing verdicts only.
    "left_out": _seen("file_verdicts lv", "lv.product = {} AND lv.transient = 0"),
    "added_from": "a.added_at >= {}",
    "added_to": "a.added_at <= {}",
    "duration_min": "a.duration_ms >= {}",
    "duration_max": "a.duration_ms <= {}",
    # The shorter side, because "1080p" names the short side of a portrait clip too.
    "height_min": "MIN(a.width, a.height) >= {}",
    "height_max": "MIN(a.width, a.height) <= {}",
    "size_min": "a.size_bytes >= {}",
    "size_max": "a.size_bytes <= {}",
    # Folded; COALESCE keeps a never-probed NULL from dropping the row out of a NOT.
    "vcodec": "LOWER(COALESCE(a.vcodec, '')) = LOWER({})",
    "acodec": "LOWER(COALESCE(a.acodec, '')) = LOWER({})",
    "has_audio": "COALESCE(a.acodec, '') <> ''",
    # Square is its own answer; an unmeasured file answers neither way.
    "orientation": (
        "CASE WHEN a.width IS NULL OR a.height IS NULL THEN NULL"
        " WHEN a.width > a.height THEN 'landscape'"
        " WHEN a.width < a.height THEN 'portrait'"
        " ELSE 'square' END = {}"
    ),
    # HOW A FILE CAME TO BE ENRICHED: one predicate per writer, because a file can be under several.
    "enriched_stash": (
        "(EXISTS (SELECT 1 FROM asset_stash_box_matches sm WHERE sm.asset_id = a.id"
        " AND sm.state = 'applied')"
        " OR EXISTS (SELECT 1 FROM asset_people ep WHERE ep.asset_id = a.id"
        " AND ep.source = 'stash_box')"
        " OR EXISTS (SELECT 1 FROM asset_tags et WHERE et.asset_id = a.id"
        " AND et.source = 'stash_box'))"
    ),
    # Matched or agreed to; a face only proposed has enriched nothing.
    "enriched_faces": (
        "EXISTS (SELECT 1 FROM face_tracks ft WHERE ft.asset_id = a.id"
        " AND ft.person_id IS NOT NULL AND ft.attribution IN ('matched', 'confirmed'))"
    ),
    # WHICH stash-box, by slug. Applied matches only: a person or tag a box wrote carries no box id.
    "enriched_box": (
        "EXISTS (SELECT 1 FROM asset_stash_box_matches sbm"
        " JOIN stash_boxes sbb ON sbb.id = sbm.box_id"
        " WHERE sbm.asset_id = a.id AND sbm.state = 'applied' AND sbb.slug = {})"
    ),
    # A person or a filing a FOLDER NAME gave, confirmed or not; bracketed, as `OR` binds loosely.
    "enriched_folder": (
        "(EXISTS (SELECT 1 FROM asset_people ep WHERE ep.asset_id = a.id AND ep.source = 'folder')"
        " OR EXISTS (SELECT 1 FROM asset_usernames ea WHERE ea.asset_id = a.id"
        " AND ea.source = 'folder'))"
    ),
    # The file's NAME gave a username: a filing, because one username can be several people.
    "enriched_filename": (
        "EXISTS (SELECT 1 FROM asset_usernames ea WHERE ea.asset_id = a.id"
        " AND ea.source = 'filename')"
    ),
    # A site's mark printed on the PICTURE.
    "enriched_watermark": (
        "EXISTS (SELECT 1 FROM asset_usernames ea WHERE ea.asset_id = a.id"
        " AND ea.source = 'watermark')"
    ),
    # The pictures' metadata named the username behind the number in the file's name.
    "enriched_metadata": (
        "EXISTS (SELECT 1 FROM asset_usernames ea WHERE ea.asset_id = a.id"
        " AND ea.source = 'metadata')"
    ),
    "enriched_acoustid": (
        "EXISTS (SELECT 1 FROM song_files ea WHERE ea.asset_id = a.id AND ea.source = 'acoustid')"
    ),
    # A FILE MARKED "DO NOT SWAP"; a swap's offer is the one reader.
    "kept_from_swaps": KEPT_FROM_SWAPS_HERE,
    # The facet column's CASE, a file under exactly one value, over every ask in `stash_box_scans`.
    "enrichment": (
        "(CASE WHEN " + KEPT_LOCAL_HERE + " THEN 'local'"
        " WHEN "
        + _LAST_ASKED
        + " IS NULL THEN 'never'"
        + ASKED_BANDS.format(at=_LAST_ASKED)
        + ") = {}"
    ),
    "created": "(" + FILE_MADE_BY + ") = {}",
    # Every file with a value but `library` is among these, a list read once.
    "made_here": "a.id IN (" + FILES_MADE_HERE + ")",
    # WHAT THE PEOPLE ON A FILE ARE LIKE: an entry per column, as none binds; UPPER on both sides.
    "gender": _person("UPPER(p.gender) = UPPER({})"),
    "hair": _person("UPPER(p.hair_color) = UPPER({})"),
    "eyes": _person("UPPER(p.eye_color) = UPPER({})"),
    "ethnicity": _person("UPPER(p.ethnicity) = UPPER({})"),
    "nationality": _person("UPPER(p.country) = UPPER({})"),
    "breasts": _person("UPPER(p.breast_type) = UPPER({})"),
    # A flag, so it binds nothing and `pmv:no` is its negation.
    "pmv_creator": _person("p.pmv_creator = 1"),
    # The text the facet column groups by, so a row and its filter describe one set.
    "height": _person(HEIGHT_BAND.format(col="p.height_cm") + " = {}"),
    # Two values: the ends of the span the parser read (`AGE_WITHIN`).
    "age": _person(AGE_WITHIN.format(age=AGE_YEARS.format(col="p.birth_date"))),
    # The year as text, as the People wall's Career start column groups it.
    "career": _person("CAST(p.career_start_year AS TEXT) = {}"),
    # By NAME, as the column groups them: two usernames so called are one row and one filter.
    "username_named": _seen("asset_usernames un", "un.username_id IN (" + _USERNAMES_CALLED + ")"),
    "artist_named": _seen("song_files sfn", "sfn.song_id IN (" + _SONGS_CREDITING + ")"),
    # The files a column read through a link can give a value, read first as a list so the column
    # costs those files and not the library; every file with a value is among them.
    **{
        "carries_" + word: _person(f"p.{column} IS NOT NULL")
        for word, column in PERSON_COLUMNS.items()
    },
    "carries_usernames": _seen("asset_usernames cu", "1"),
    "carries_artists": _seen(
        "song_files cs", "cs.song_id IN (SELECT csa.song_id FROM song_artists csa)"
    ),
    "carries_duration": "a.id IN (SELECT cd.id FROM assets cd WHERE cd.duration_ms IS NOT NULL)",
    "carries_left_out": (
        "a.id IN (SELECT cv.asset_id FROM file_verdicts cv WHERE cv.transient = 0)"
    ),
    "carries_network": "a.id IN (SELECT cn.asset_id" + IN_A_NETWORK + ")",
    "asked_or_local": "a.id IN (" + _ASKED_OR_LOCAL + ")",
    # The year, because a facet over exact dates is a column of ones; no date compares false.
    "released": "substr(COALESCE(a.release_date, ''), 1, 4) = {}",
    "container": "LOWER(COALESCE(a.container, '')) = LOWER({})",
    # Either name, the one it arrived with or its current one. Escaped by `like_anywhere`. Anybody
    # but an admin is matched on the name they are shown, the first present copy's
    # (`names_on_disk`), never on another copy's.
    "filename": (
        "(LOWER(COALESCE(a.original_filename, '')) LIKE LOWER({}) ESCAPE '\\'"
        " OR EXISTS (SELECT 1 FROM asset_locations al WHERE al.asset_id = a.id"
        " AND LOWER(COALESCE(al.filename, '')) LIKE LOWER({}) ESCAPE '\\'"
        " AND (EXISTS (SELECT 1 FROM users fu WHERE fu.id = :viewer AND fu.role = 'admin')"
        " OR al.id = (SELECT fl.id FROM asset_locations fl WHERE fl.asset_id = a.id"
        " AND fl.status = 'present' ORDER BY fl.first_seen_at, fl.id LIMIT 1))))"
    ),
    # The name somebody gave it, not its name on disk.
    "title": "LOWER(COALESCE(a.title, '')) LIKE LOWER({}) ESCAPE '\\'",
    # Anywhere, since sites write artist and title in either order.
    "music": "LOWER(COALESCE(a.music, '')) LIKE LOWER({}) ESCAPE '\\'",
    # THE FILES SHARING A SONG WITH ONE FILE, one hop, as the Same music strip draws them; the file
    # bridged through must be visible, or a hidden file would be described out of visible ones.
    "same_music": (
        # A pair is read once, from either side, by its keys: read twice, the whole table was walked.
        f"a.id IN (WITH d(id) AS (SELECT {_other('m', '{0}')} FROM music_pairs m"  # noqa: S608
        " WHERE m.a_id = {0} OR m.b_id = {1})"
        " SELECT g.id FROM users u CROSS JOIN (SELECT id FROM d"
        f" UNION SELECT {_other('p', 'b.id')} FROM d b CROSS JOIN viewer_assets va"
        " ON va.user_id = :viewer AND va.asset_id = b.id AND va.concealed = 0"
        " CROSS JOIN music_pairs p ON p.a_id = b.id OR p.b_id = b.id) g"
        f" WHERE {SEES_EVERY_FILE} AND g.id <> {{2}}"
        " UNION ALL SELECT sv.asset_id FROM users u CROSS JOIN viewer_assets sv WHERE u.id = :viewer"
        f" AND NOT ({SEES_EVERY_FILE}) AND sv.user_id = :viewer AND sv.asset_id <> {{2}}"
        " AND (EXISTS (SELECT 1 FROM music_pairs mx WHERE mx.a_id = MIN(sv.asset_id, {2})"
        " AND mx.b_id = MAX(sv.asset_id, {2}))"
        + _bridged("a_id", "b_id")
        + _bridged("b_id", "a_id")
        + "))"
    ),
    # Named because the relevance ordering binds the same text.
    "text_match": _words_in(
        "f.assets_fts MATCH :text_match",
        ":text_match",
        (":text_likes", _LIKE_TERM),
        (":text_globs", "GLOB trm.value"),
    ),
    # Each of these words is on the file somewhere besides the aliases named (`alias_sources`).
    # Only a file a held alias was written to can be found by one: those are tested, as a list
    # read once, and every other match costs a look into it.
    "not_by_held_alias": (
        f"a.id NOT IN (SELECT on_one.asset_id FROM ({_FILES_OF_HELD_ALIASES}) on_one"  # noqa: S608
        " WHERE EXISTS (SELECT 1 FROM json_each({0}) trm WHERE substr(trm.value, 1, 1) <> 'A'"
        " AND NOT EXISTS (SELECT 1 FROM assets_fts_rows r CROSS JOIN assets_fts f"
        f" ON f.rowid = r.fts_rowid WHERE r.asset_id = on_one.asset_id AND ({_HOLDS_BESIDES_NAMES}"
        f" OR ({_holds('f.path')} AND EXISTS (SELECT 1 FROM users u WHERE {SEES_EVERY_FILE}))))"
        " AND NOT EXISTS (SELECT 1 FROM asset_people ap JOIN people p ON p.id = ap.person_id"
        f" WHERE ap.asset_id = on_one.asset_id AND ({_holds('p.name')} OR EXISTS (SELECT 1"
        f" FROM people_aliases al WHERE al.person_id = p.id AND {_holds('al.alias')}"
        f" AND {_NOT_AN_ALIAS_HELD})))"
        " AND NOT EXISTS (SELECT 1 FROM asset_usernames au JOIN usernames n ON n.id = au.username_id"
        " JOIN sites s ON s.id = n.site_id"
        f" WHERE au.asset_id = on_one.asset_id AND ({_holds('s.name')} OR EXISTS (SELECT 1"
        f" FROM site_aliases al WHERE al.site_id = s.id AND {_holds('al.alias')}"
        f" AND {_NOT_AN_ALIAS_HELD})))))"
    ),
    # Terms too short for the trigram index: no index answers them, so each file the rest of the
    # filter keeps is tested by its own indexed row. Asked alone, every file is tested anyway, and
    # one pass over the index is cheaper (`_TEXT_SCANNED`).
    "text_contains": (
        "EXISTS (SELECT 1 FROM assets_fts_rows r CROSS JOIN assets_fts f"  # noqa: S608
        " ON f.rowid = r.fts_rowid WHERE r.asset_id = a.id AND CASE"
        f" WHEN EXISTS (SELECT 1 FROM users u WHERE {SEES_EVERY_FILE}) THEN NOT EXISTS"
        f" (SELECT 1 FROM json_each(:text_contains) trm WHERE {_no_column(_LIKE_TERM)})"
        " ELSE NOT EXISTS (SELECT 1 FROM json_each(:text_contains) trm"
        f" WHERE {_no_column(_LIKE_TERM, _TOLD_COLUMNS)}) END)"
    ),
}

#: `text_contains` for a filter nothing else narrows: one pass over the index, as a list.
_TEXT_SCANNED = _words_in(
    f"NOT EXISTS (SELECT 1 FROM json_each(:text_contains) trm WHERE {_no_column(_LIKE_TERM)})",  # noqa: S608
    ":text_contains",
    (":text_contains", _LIKE_TERM),
)

#: `title` for a term the titles' trigram index holds: its candidates, then the LIKE itself, so the
#: answer is the LIKE's exactly. The index folds every case LIKE folds and more, so it never drops
#: a file the LIKE keeps. Keyed through `asset_title_rows` (content schema).
TITLE_INDEXED = (
    "(a.id IN (SELECT m.asset_id FROM asset_titles_fts t CROSS JOIN asset_title_rows m"  # noqa: S608
    " ON m.fts_rowid = t.rowid WHERE asset_titles_fts MATCH {0}) AND "
    + PREDICATES["title"].replace("{}", "{1}")
    + ")"
)


def _title_term(pattern: object) -> str | None:
    """The literal a `like_anywhere` pattern asks for, when the trigram index can hold it: three
    characters or more, no wildcard and no NUL inside (FTS5 ends a phrase at a NUL and refuses
    it as unterminated); else None, and the LIKE answers alone. Inside the phrase's quotes every
    other character is literal, a quote doubled, so no operator or column name typed can act."""
    if not isinstance(pattern, str) or len(pattern) < 2:
        return None
    if not (pattern.startswith("%") and pattern.endswith("%")):
        return None
    term: list[str] = []
    escaped = False
    for char in pattern[1:-1]:
        if escaped:
            term.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char in "%_":
            return None
        else:
            term.append(char)
    if escaped or len(term) < MIN_TEXT_TERM or "\x00" in term:
        return None
    return '"' + "".join(term).replace('"', '""') + '"'


#: `media_type` for a read of every file the filter keeps: the kinds' rows off their index.
_KINDS_LISTED = "a.rowid IN (SELECT k.rowid FROM assets k WHERE k.media_type IN (SELECT value FROM json_each({})))"

#: `folder` for a page walked in its order's index: each file walked asks whether a copy of it is
#: in the subtree, so the walk stops at the page rather than first listing the folder's copies. Any
#: file the walk reaches is one this viewer may see, which `_seen` otherwise asks.
_FOLDER_PROBED = (
    "EXISTS (SELECT 1 FROM asset_locations l CROSS JOIN in_scope s"  # noqa: S608 (fixed text)
    " ON s.folder_id = l.folder_id"
    f" WHERE l.asset_id = a.id AND {_IN_THE_FOLDERS})"
)

#: The conditions that are words.
_WORD_KEYS = frozenset({"text_match", "text_contains"})

#: The words no index answers, which leave a filter of nothing else unnarrowed. A word the index
#: holds narrows like any other condition: its matches are few beside the library, and the short
#: words are then tested on those files alone.
_UNINDEXED_WORDS = frozenset({"text_contains"})

#: What leaves a filter unnarrowed: those words, and the look again for a held alias, which only
#: takes away files of who the alias is on.
_NARROWS_NOTHING = _UNINDEXED_WORDS | {"not_by_held_alias"}


def _narrows_besides_words(node: Node) -> bool:
    """Whether a condition that narrows must hold for every file the filter keeps."""
    if isinstance(node, AllOf):
        return any(_narrows_besides_words(part) for part in node.parts)
    return not (isinstance(node, Where) and node.key in _NARROWS_NOTHING)


def _word_leaves(node: Node) -> set[str]:
    """The word conditions anywhere in a tree."""
    if isinstance(node, Where):
        return {node.key} & _WORD_KEYS
    if isinstance(node, Not):
        return _word_leaves(node.part)
    return {key for part in node.parts for key in _word_leaves(part)}


#: How many parameters each template binds, derived so the two cannot disagree.
_ARITY = {
    key: len(set(re.findall(r"\{(\d+)\}", t))) or t.count("{}") for key, t in PREDICATES.items()
}

#: The set-valued leaves, derived so a new one cannot bind a bare string into `json_each`.
_SET_VALUED = frozenset(
    key for key, t in PREDICATES.items() if re.search(r"json_each\(\{0?\}\)", t)
)


@dataclass(frozen=True, slots=True)
class Where:
    """One condition: which fixed predicate, and what it binds."""

    key: str
    values: tuple[object, ...] = ()

    def __post_init__(self) -> None:
        if self.key not in PREDICATES:
            raise ConstraintError(f"{self.key!r} is not a condition")
        expected = _ARITY[self.key]
        # A set-valued leaf binds ONE parameter, the array.
        given = 1 if self.key in _SET_VALUED else len(self.values)
        if given != expected:
            raise ConstraintError(f"{self.key!r} binds {expected} values, not {given}")
        if self.key in _SET_VALUED:
            # Deduplicated and ordered, so two ways of asking one question are equal filters.
            ordered = sorted(dict.fromkeys(self.values), key=str)
            object.__setattr__(self, "values", tuple(ordered))
        if self.key == "media_type":
            for value in self.values:
                if value not in MEDIA_TYPES:
                    raise ConstraintError(f"{value!r} is not a kind of media")
        if self.key == "same_music" and not all(
            isinstance(value, str) and is_id(value) for value in self.values
        ):
            raise ConstraintError("same_music takes the ID of one file")


@dataclass(frozen=True, slots=True)
class AllOf:
    """Every one of these holds; empty constrains nothing."""

    parts: tuple[Node, ...] = ()


@dataclass(frozen=True, slots=True)
class AnyOf:
    """At least one of these holds; empty, NOTHING does (see the module docstring)."""

    parts: tuple[Node, ...] = ()


@dataclass(frozen=True, slots=True)
class Not:
    """The opposite of what is inside it."""

    part: Node


Node = Where | AllOf | AnyOf | Not


# --- the filter -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AssetFilter:
    """Everything a query asked for, resolved to values and arranged as a tree."""

    #: The tree. `All(())` constrains nothing.
    where: Node = field(default_factory=AllOf)

    #: Also kept beside the tree for the relevance ordering, which binds the same `:text_match`.
    text: str | None = None

    #: Every folder group named in the tree, expanded once by the read.
    folder_scope: Groups = ()

    #: One depth for the filter: only a control asks for one, naming one folder.
    folder_depth: FolderDepth = FolderDepth.SUBTREE

    #: Nearest files to a search by meaning, closest first; ordering only, handed in as data.
    neighbours: tuple[tuple[str, float], ...] = ()

    #: The shortest video this user keeps a place in, or None; the access layer reads none.
    resume_min_ms: int | None = None

    #: A delete holds files now, so the read leaves them out (`NOT_LEAVING`). Set by the read that
    #: found one, never by a caller: with none the statement is the one it always was.
    leaving: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "folder_scope", _normalised(self.folder_scope))

        # Refused rather than defaulted: the default is the wider answer.
        try:
            object.__setattr__(self, "folder_depth", FolderDepth(self.folder_depth))
        except ValueError:
            raise ConstraintError(f"{self.folder_depth!r} is not a folder depth") from None

        text = None if self.text is None else " ".join(self.text.split())
        object.__setattr__(self, "text", text or None)
        if (
            self.text is not None
            and fts_match(self.text) is None
            and fts_contains(self.text) is None
        ):
            raise ConstraintError("that text contains nothing anything could be matched by")
        # A word condition binds the filter's own text; with none to bind it asks nothing.
        for key in _word_leaves(self.where):
            words = fts_match if key == "text_match" else fts_contains
            if words(self.text) is None:
                raise ConstraintError(f"{key!r} needs words it can be matched by")

    def as_asked(self) -> AssetFilter:
        """This filter with a delete's files counted in, as its caller asked it."""
        return replace(self, leaving=False)

    def also(self, extra: Node) -> AssetFilter:
        """This filter with one more condition every row has to meet."""
        return replace(self, where=AllOf((self.where, extra)))

    def predicate(
        self, *, whole: bool = False, walked: bool = False
    ) -> tuple[str, dict[str, object]]:
        """The filter as one SQL expression and its parameters, one conjunct of a fixed AND chain.
        `whole` is for a read of every file it keeps, a count or a column, not a page; `walked`
        for a page walked in its order's index, whose files are each tested as it passes them."""
        emitter = _Emitter(
            scan_words=not _narrows_besides_words(self.where), whole=whole, walked=walked
        )
        sql = emitter.emit(self.where)
        if self.leaving:
            sql = splice(_LISTED, FILTER=sql, NOT_LEAVING=NOT_LEAVING)
        bound: dict[str, object] = dict(emitter.bound)
        match = fts_match(self.text)
        bound["text_match"] = match
        bound["text_contains"] = fts_contains(self.text)
        bound["text_likes"], bound["text_globs"] = fts_patterns(self.text)
        bound["folder_ids_groups"] = _json(self.folder_scope)
        # Always bound: the recursive arm of `in_scope` reads it.
        bound["folder_depth_direct"] = 1 if self.folder_depth is FolderDepth.DIRECT else 0
        # Always bound: the `viewed` facet reads it too.
        bound["resume_min_ms"] = self.resume_min_ms
        # A list, so an empty one keeps a NULL away from FTS5.
        bound["text_rank"] = None if match is None else json.dumps([match])
        # NULL when there is nothing to order by, so every file ties.
        bound["semantic_rank"] = (
            json.dumps([[asset_id, distance] for asset_id, distance in self.neighbours])
            if self.neighbours
            else None
        )
        return sql, bound


#: The conditions any of several of which is written as one list: a list each would be read once
#: for each, and tested against every file besides.
_ANY_LISTED = frozenset({"media_type", "folder"})


def _any_listed(parts: tuple[Node, ...]) -> tuple[Node, ...]:
    """The sides of an OR with those of one condition in `_ANY_LISTED` as one side."""
    kept: dict[object, Node] = {}
    for at, part in enumerate(parts):
        if not isinstance(part, Where) or part.key not in _ANY_LISTED:
            kept[at] = part
            continue
        held = kept.get(part.key)
        values = held.values if isinstance(held, Where) else ()
        kept[part.key] = Where(part.key, values + part.values)
    return tuple(kept.values())


class _Emitter:
    """Walks a tree and writes it out, naming each parameter it binds."""

    def __init__(
        self, *, scan_words: bool = False, whole: bool = False, walked: bool = False
    ) -> None:
        self.bound: dict[str, object] = {}
        self._next = 0
        self._scan_words = scan_words
        self._whole = whole
        self._walked = walked

    def _name(self, value: object) -> str:
        name = f"p{self._next}"
        self._next += 1
        self.bound[name] = value
        return f":{name}"

    def emit(self, node: Node) -> str:
        if isinstance(node, Where):
            if node.key == "text_contains" and self._scan_words:
                return _TEXT_SCANNED
            indexed = _title_term(node.values[0]) if node.key == "title" else None
            if indexed is not None:
                return TITLE_INDEXED.format(self._name(indexed), self._name(node.values[0]))
            template = PREDICATES[node.key]
            if node.key == "media_type" and self._whole:
                template = _KINDS_LISTED
            elif node.key == "folder" and self._walked:
                template = _FOLDER_PROBED
            if node.key in _SET_VALUED:
                return template.format(self._name(json.dumps(list(node.values))))
            return template.format(*(self._name(value) for value in node.values))
        if isinstance(node, Not):
            return f"NOT {self.emit(node.part)}"
        # Literals, since empty parentheses are not SQL; ANY of nothing must never mean everything.
        joiner = " AND " if isinstance(node, AllOf) else " OR "
        if not node.parts:
            return "1" if isinstance(node, AllOf) else "0"
        parts = node.parts if isinstance(node, AllOf) else _any_listed(node.parts)
        if len(parts) == 1 and isinstance(parts[0], Where) and parts[0].key in _ANY_LISTED:
            return self.emit(parts[0])
        # A condition asked twice is written once, or a search full of a long one is refused.
        return "(" + joiner.join(self.emit(part) for part in dict.fromkeys(parts)) + ")"


#: What an emitted filter may be made of, read by the test that proves it.
CONNECTORS = ("(", ")", " AND ", " OR ", "NOT ", "1", "0")

#: A generated parameter name, which is the only thing ever substituted into a template.
PARAMETER = re.compile(r":p\d+")


def _normalised(values: Iterable[Sequence[str]]) -> Groups:
    """Groups with each one's members deduplicated and ordered, for stable equality."""
    return tuple(tuple(sorted(dict.fromkeys(group))) for group in values)


def _json(groups: Groups) -> str | None:
    """The one folder parameter, or None when no folder was named."""
    if not groups:
        return None
    return json.dumps([list(group) for group in groups])


NO_FILTER = AssetFilter()

#: The filter nothing satisfies: a query that could not mean anything must never widen.
MATCHES_NOTHING = AssetFilter(where=AnyOf())


def title_filter(word: str) -> AssetFilter:
    """Files whose title contains a word."""
    return AssetFilter(where=Where("title", (like_anywhere(word.strip()),)))


def music_filter(word: str) -> AssetFilter:
    """Files whose music field, their song's name, contains a word."""
    return AssetFilter(where=Where("music", (like_anywhere(word.strip()),)))


def same_music_where(asset_id: str) -> Where:
    """The files sharing a song with this one (`same_music:<id>`)."""
    return Where("same_music", (asset_id.strip(),) * _ARITY["same_music"])


def clamp_rating(value: int) -> int:
    """A star count that the schema can hold. `rating:9+` means the top ones, not an error."""
    return max(MIN_RATING, min(MAX_RATING, value))
