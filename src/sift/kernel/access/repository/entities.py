# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

from sift.kernel.access.alias_sources import alias_held
from sift.kernel.access.constraints import ENTITY_FACETS, EntityFacet
from sift.kernel.access.filter_parts import foreign_shelf
from sift.kernel.access.kept_counts import FILES, CountsOf, any_shown, kept_counts, owed_to_cards
from sift.kernel.access.loop_reach import loop_id_shown
from sift.kernel.access.merging import going, not_going
from sift.kernel.access.photo_sets_deleting import not_being_deleted
from sift.kernel.access.repository.wall_collections import _COLLECTIONS, _COLLECTIONS_STORED
from sift.kernel.access.repository.wall_collections import (
    _VISIBLE_COLLECTIONS as _VISIBLE_COLLECTIONS,
)
from sift.kernel.access.repository.wall_collections import (
    collections_position as collections_position,
)
from sift.kernel.access.repository.wall_collections import collections_query as collections_query
from sift.kernel.access.repository.wall_loops import loops_position as loops_position
from sift.kernel.access.repository.wall_loops import loops_query as loops_query
from sift.kernel.access.repository.wall_people import (
    _A_USERNAME_SHOWS_ITS_PERSON,
    _PEOPLE,
    _PEOPLE_STORED,
)
from sift.kernel.access.repository.wall_people import PERSON_BY_ID as PERSON_BY_ID
from sift.kernel.access.repository.wall_people import people_position as people_position
from sift.kernel.access.repository.wall_people import people_query as people_query
from sift.kernel.access.repository.wall_photo_sets import _PHOTO_SETS, _PHOTO_SETS_STORED
from sift.kernel.access.repository.wall_photo_sets import photo_sets_position as photo_sets_position
from sift.kernel.access.repository.wall_photo_sets import photo_sets_query as photo_sets_query
from sift.kernel.access.repository.wall_sites import _SITES, _SITES_STORED
from sift.kernel.access.repository.wall_sites import SITE_BY_ID as SITE_BY_ID
from sift.kernel.access.repository.wall_sites import SITES_BY_ID as SITES_BY_ID
from sift.kernel.access.repository.wall_sites import sites_position as sites_position
from sift.kernel.access.repository.wall_sites import sites_query as sites_query
from sift.kernel.access.repository.wall_songs import _SONGS, _SONGS_STORED
from sift.kernel.access.repository.wall_songs import songs_position as songs_position
from sift.kernel.access.repository.wall_songs import songs_query as songs_query
from sift.kernel.access.repository.wall_tags import _TAGS, _TAGS_STORED
from sift.kernel.access.repository.wall_tags import TAG_BY_ID as TAG_BY_ID
from sift.kernel.access.repository.wall_tags import TAGS_BY_ID as TAGS_BY_ID
from sift.kernel.access.repository.wall_tags import tags_position as tags_position
from sift.kernel.access.repository.wall_tags import tags_query as tags_query
from sift.kernel.access.repository.wall_usernames import _VISIBLE_USERNAMES as _VISIBLE_USERNAMES
from sift.kernel.access.repository.wall_usernames import usernames_position as usernames_position
from sift.kernel.access.repository.wall_usernames import usernames_query as usernames_query
from sift.kernel.access.repository.walls import (
    _FILTER_AT,
    _NOTHING,
    _narrowed,
    _row_narrowed,
    _Wall,
    _wall,
    shown,
    tag_shows,
)
from sift.kernel.access.repository.walls import ENTITY_SORT_KEYS as ENTITY_SORT_KEYS
from sift.kernel.access.repository.walls import ENTITY_SORT_SEEN as ENTITY_SORT_SEEN
from sift.kernel.access.repository.walls import SONG_SORT_KEYS as SONG_SORT_KEYS
from sift.kernel.access.repository.walls import _entity_sort as _entity_sort
from sift.kernel.access.sites import SITE_CONCEALED, SITE_REACH
from sift.kernel.access.visibility_owed_cards import PAIRS_OF_CARDS
from sift.kernel.sql_splice import splice

_WALLS: dict[str, _Wall] = {
    "person": _PEOPLE,
    "site": _SITES,
    "tag": _TAGS,
    "collection": _COLLECTIONS,
    "photo_set": _PHOTO_SETS,
    "song": _SONGS,
}

if set(_WALLS) != set(ENTITY_FACETS):  # pragma: no cover
    raise RuntimeError("the walls and the facets they are counted along name different nouns")


_AMONG = "\n   AND ({value}) IN (SELECT value FROM json_each(:among))"


def _facet_statement(
    wall: _Wall, facet: EntityFacet, matched: bool = False, among: bool = False
) -> str:
    for text in (facet.value, facet.narrow, facet.joins):
        if text and re.search(r"\b" + re.escape(wall.alias) + r"\.", text):
            break
    else:  # pragma: no cover
        raise RuntimeError(f"a facet of {wall.source} never mentions the alias {wall.alias!r}")
    label = "NULL" if facet.label is None else facet.label
    return (
        wall.ctes
        + "\nSELECT "
        + facet.value
        + " AS facet_value,"
        + "\n       "
        + label
        + " AS facet_label,"
        + "\n       COUNT(DISTINCT "
        + wall.alias
        + ".id) AS facet_count"
        + wall.from_at
        + facet.joins
        + wall.body
        + "\n   AND ("
        + facet.value
        + ") IS NOT NULL AND ("
        + facet.value
        + ") <> ''"
        + (f"\n   AND instr(LOWER({label}), LOWER(:match)) > 0" if matched else "")
        + (_AMONG.format(value=facet.value) if among else "")
        + "\n GROUP BY facet_value, facet_label"
        + "\n ORDER BY facet_count DESC, facet_value ASC"
        + "\n LIMIT :limit\n"
    )


_FACET_STATEMENTS: dict[tuple[str, str], str] = {
    (subject, key): _facet_statement(_WALLS[subject], facet)
    for subject, facets in ENTITY_FACETS.items()
    for key, facet in facets.items()
}

_STORED_WALLS: dict[str, _Wall] = {
    "person": _wall(_PEOPLE_STORED, "_PEOPLE_STORED"),
    "site": _wall(_SITES_STORED, "_SITES_STORED"),
    "tag": _wall(_TAGS_STORED, "_TAGS_STORED"),
    "collection": _wall(_COLLECTIONS_STORED, "_COLLECTIONS_STORED"),
    "photo_set": _wall(_PHOTO_SETS_STORED, "_PHOTO_SETS_STORED"),
    "song": _wall(_SONGS_STORED, "_SONGS_STORED"),
}

if set(_STORED_WALLS) != set(_WALLS):  # pragma: no cover
    raise RuntimeError("a wall has no stored-count form for its unfiltered facets")

_STORED_FACET_STATEMENTS: dict[tuple[str, str], str] = {
    (subject, key): _facet_statement(_STORED_WALLS[subject], facet)
    for subject, facets in ENTITY_FACETS.items()
    for key, facet in facets.items()
}


def _filter_spliced(statement: str, where: str) -> str:
    return statement.replace(_FILTER_AT, "\n     AND (" + where + ")\n", 1)


_MATCHED_STATEMENTS: dict[tuple[bool, str, str], str] = {
    (stored, subject, key): _facet_statement(
        (_STORED_WALLS if stored else _WALLS)[subject], facet, matched=True
    )
    for stored in (False, True)
    for subject, facets in ENTITY_FACETS.items()
    for key, facet in facets.items()
    if facet.label is not None
}

_AMONG_STATEMENTS: dict[tuple[bool, str, str], str] = {
    (stored, subject, key): _facet_statement(
        (_STORED_WALLS if stored else _WALLS)[subject], facet, among=True
    )
    for stored in (False, True)
    for subject, facets in ENTITY_FACETS.items()
    for key, facet in facets.items()
    if facet.coded
}


def entity_facet_query(
    subject: str,
    facet: str,
    where: str,
    rows: str = _NOTHING,
    *,
    matched: bool = False,
    among: bool = False,
) -> str:
    stored = not _narrowed(where)
    if among:
        statement = _AMONG_STATEMENTS[(stored, subject, facet)]
    elif matched:
        statement = _MATCHED_STATEMENTS[(stored, subject, facet)]
    else:
        statement = (_STORED_FACET_STATEMENTS if stored else _FACET_STATEMENTS)[(subject, facet)]
    return _row_narrowed(statement if stored else _filter_spliced(statement, where), rows)


_ALIAS_TARGETS = splice(
    """
WITH
matched(person_id) AS (
  SELECT id FROM people WHERE :is_admin = 1 AND name = :term COLLATE NOCASE
  UNION
  SELECT al.person_id FROM people_aliases al
   WHERE :is_admin = 1 AND al.alias = :term COLLATE NOCASE AND NOT {{HELD}}
  UNION
  SELECT person_id FROM usernames
   WHERE :is_admin = 1 AND person_id IS NOT NULL AND name = :term COLLATE NOCASE
  UNION
  SELECT p.id FROM people p
   WHERE :is_admin = 0 AND {{SHOWN}}
     AND (p.name = :term COLLATE NOCASE
          OR EXISTS (SELECT 1 FROM people_aliases al
                      WHERE al.person_id = p.id AND al.alias = :term COLLATE NOCASE
                        AND NOT {{HELD}})
          OR EXISTS (SELECT 1 FROM usernames un
                      WHERE un.person_id = p.id AND un.name = :term COLLATE NOCASE
                        AND {{USERNAME_SHOWN}}))
)
SELECT p.id
  FROM people p
  JOIN matched m ON m.person_id = p.id
 WHERE (:reveal_named = 1
        OR NOT EXISTS (SELECT 1 FROM person_user_state hp
                        WHERE hp.person_id = p.id AND hp.user_id = :viewer AND hp.hidden = 1))
   AND (:is_admin = 1 OR EXISTS (SELECT 1 FROM {{KEPT}} e
         WHERE e.user_id = :viewer AND e.kind = 'person' AND e.object_id = p.id
           AND e.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE e.concealed END > 0))
 ORDER BY COALESCE(p.name_sort, p.name) ASC, p.id ASC
 LIMIT :limit
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'person'", object_id="p.id"),
    HELD=alias_held("person", "al"),
    SHOWN=shown("person", "p"),
    USERNAME_SHOWN=_A_USERNAME_SHOWS_ITS_PERSON.format(u="un"),
)


CARD_TABS: dict[str, tuple[str, ...]] = {
    "person": ("photo_sets", "loops", "tags", "sites", "collections", "songs"),
    "tag": ("photo_sets", "loops", "people", "sites", "collections", "songs"),
    "site": ("photo_sets", "loops", "sites_within", "people", "tags", "collections", "songs"),
    "collection": ("loops", "people", "tags", "sites", "songs"),
    "photo_set": ("people", "tags", "sites"),
    "song": ("loops", "people", "tags", "sites", "collections"),
}

CARD_TAB_OF_KIND: dict[str, str] = {
    "person": "people",
    "tag": "tags",
    "photo_set": "photo_sets",
    "collection": "collections",
    "site": "sites",
    "loop": "loops",
    "song": "songs",
    "sites_within": "sites_within",
}

_ALIVE_PAIR = splice(
    "(EXISTS (SELECT 1 FROM {{CARD_FIRST}} ap"
    " WHERE ap.user_id = :viewer AND ap.kind_a = :kind AND ap.id_a = s.id"
    " AND ap.kind_b = '{partner_kind}' AND ap.id_b = {partner}"
    " AND CASE WHEN :reveal = 1 THEN ap.permitted ELSE ap.permitted - ap.concealed END > 0)"
    " OR EXISTS (SELECT 1 FROM {{CARD_SECOND}} ap"
    " WHERE ap.user_id = :viewer AND ap.kind_a = '{partner_kind}' AND ap.id_a = {partner}"
    " AND ap.kind_b = :kind AND ap.id_b = s.id"
    " AND CASE WHEN :reveal = 1 THEN ap.permitted ELSE ap.permitted - ap.concealed END > 0))",
    CARD_FIRST=kept_counts(
        CountsOf.PAIR,
        *FILES,
        reader=":viewer",
        kind_a=":kind",
        id_a="s.id",
        kind_b="'{partner_kind}'",
        id_b="{partner}",
        card="a",
    ),
    CARD_SECOND=kept_counts(
        CountsOf.PAIR,
        *FILES,
        reader=":viewer",
        kind_a="'{partner_kind}'",
        id_a="{partner}",
        kind_b=":kind",
        id_b="s.id",
        card="b",
    ),
)

_CARD_COUNTS = splice(
    """
WITH RECURSIVE{{OWED_CARDS}}
lineage(site_id, ancestor_id) AS ({{SITE_REACH}}),
page(id) AS (SELECT value FROM json_each(:ids)),
sides(id, side) AS (
  SELECT page.id, ac.id
    FROM page
    JOIN lineage li ON li.ancestor_id = page.id
    JOIN usernames ac ON ac.site_id = li.site_id
   WHERE :kind = 'site'
),
reached(id, kind, partner) AS (
  SELECT s.id, p.kind_b, p.id_b
    FROM sides s
    CROSS JOIN {{USERNAME_FIRST}} p
      ON p.user_id = :viewer AND p.kind_a = 'username' AND p.id_a = s.side
   WHERE CASE WHEN :reveal = 1 THEN p.permitted ELSE p.permitted - p.concealed END > 0
  UNION ALL
  SELECT s.id, p.kind_a, p.id_a
    FROM sides s
    CROSS JOIN {{USERNAME_SECOND}} p
      ON p.user_id = :viewer AND p.kind_b = 'username' AND p.id_b = s.side
   WHERE CASE WHEN :reveal = 1 THEN p.permitted ELSE p.permitted - p.concealed END > 0
  UNION ALL
  SELECT s.id, 'username', p.id_b
    FROM page s
    CROSS JOIN {{CARD_THEN_USERNAME}} p
      ON p.user_id = :viewer AND p.kind_a = :kind AND p.id_a = s.id AND p.kind_b = 'username'
   WHERE :kind != 'site'
     AND CASE WHEN :reveal = 1 THEN p.permitted ELSE p.permitted - p.concealed END > 0
  UNION ALL
  SELECT s.id, 'username', p.id_a
    FROM page s
    CROSS JOIN {{USERNAME_THEN_CARD}} p
      ON p.user_id = :viewer AND p.kind_b = :kind AND p.id_b = s.id AND p.kind_a = 'username'
   WHERE :kind != 'site'
     AND CASE WHEN :reveal = 1 THEN p.permitted ELSE p.permitted - p.concealed END > 0
),
own(id, kind, partner) AS (
  SELECT s.id, 'person', ot.person_id
    FROM page s
    CROSS JOIN person_tags ot INDEXED BY ix_person_tags_tag ON ot.tag_id = s.id
   WHERE :kind = 'tag' AND {{OWN_PERSON}}
  UNION ALL
  SELECT s.id, 'site', ot.site_id
    FROM page s
    CROSS JOIN site_tags ot INDEXED BY ix_site_tags_tag ON ot.tag_id = s.id
   WHERE :kind = 'tag' AND {{OWN_SITE}}
  UNION ALL
  SELECT s.id, 'collection', ot.collection_id
    FROM page s
    CROSS JOIN collection_tags ot INDEXED BY ix_collection_tags_tag ON ot.tag_id = s.id
   WHERE :kind = 'tag' AND {{OWN_COLLECTION}}
  UNION ALL
  SELECT s.id, 'photo_set', ot.photo_set_id
    FROM page s
    CROSS JOIN photo_set_tags ot INDEXED BY ix_pst_tag ON ot.tag_id = s.id
   WHERE :kind = 'tag' AND {{OWN_PHOTO_SET}} AND {{OWN_SET_STANDS}}
),
resolved(id, kind, partner) AS (
  SELECT id, kind, partner FROM reached WHERE kind != 'username'
  UNION ALL
  SELECT r.id, 'site', li.ancestor_id
    FROM reached r
    CROSS JOIN usernames ac ON ac.id = r.partner
    JOIN lineage li ON li.site_id = ac.site_id
   WHERE r.kind = 'username'
  UNION ALL
  SELECT s.id, 'person', ac.person_id
    FROM sides s
    CROSS JOIN usernames ac ON ac.id = s.side
   WHERE ac.person_id IS NOT NULL AND {{A_USERNAME_SHOWS_ITS_PERSON}}
  UNION ALL
  SELECT id, kind, partner FROM own WHERE kind = 'site'
),
counted(id, kind, n) AS (
  SELECT r.id, r.kind, COUNT(DISTINCT r.partner)
    FROM resolved r
   WHERE (:reveal_named = 1 OR NOT (CASE r.kind
     WHEN 'person' THEN EXISTS (SELECT 1 FROM person_user_state h
                                 WHERE h.person_id = r.partner AND h.user_id = :viewer
                                   AND h.hidden = 1)
     WHEN 'tag' THEN EXISTS (SELECT 1 FROM tag_user_state h
                              WHERE h.tag_id = r.partner AND h.user_id = :viewer AND h.hidden = 1)
     WHEN 'collection' THEN EXISTS (SELECT 1 FROM collection_user_state h
                                     WHERE h.collection_id = r.partner AND h.user_id = :viewer
                                       AND h.hidden = 1)
     WHEN 'photo_set' THEN EXISTS (SELECT 1 FROM photo_set_user_state h
                                    WHERE h.photo_set_id = r.partner AND h.user_id = :viewer
                                      AND h.hidden = 1)
     WHEN 'song' THEN EXISTS (SELECT 1 FROM song_user_state h
                               WHERE h.song_id = r.partner AND h.user_id = :viewer
                                 AND h.hidden = 1)
     WHEN 'site' THEN {{SITE_CONCEALED_PARTNER}}
     WHEN 'loop' THEN 0
     ELSE 1 END))
     AND (r.kind != 'loop' OR {{REACHED_LOOP_SHOWN}})
     AND (r.kind != 'collection' OR NOT {{FOREIGN_REACHED}})
     AND (r.kind != 'photo_set' OR {{REACHED_SET_STANDS}})
     AND {{REACHED_NOT_GOING}}
   GROUP BY r.id, r.kind
),
stored(id, kind, n) AS (
  SELECT s.id, x.partner_kind,
         CASE WHEN :reveal = 1 THEN x.permitted ELSE x.shown END
         - CASE WHEN :reveal_named = 1 THEN 0 ELSE (CASE x.partner_kind
             WHEN 'person' THEN (SELECT COUNT(*) FROM person_user_state h
                                  WHERE h.user_id = :viewer AND h.hidden = 1
                                    AND {{ALIVE_PERSON}})
             WHEN 'tag' THEN (SELECT COUNT(*) FROM tag_user_state h
                               WHERE h.user_id = :viewer AND h.hidden = 1 AND {{ALIVE_TAG}})
             WHEN 'collection' THEN (SELECT COUNT(*) FROM collection_user_state h
                                      WHERE h.user_id = :viewer AND h.hidden = 1
                                        AND {{ALIVE_COLLECTION}})
             WHEN 'photo_set' THEN (SELECT COUNT(*) FROM photo_set_user_state h
                                     WHERE h.user_id = :viewer AND h.hidden = 1
                                       AND {{ALIVE_PHOTO_SET}})
             WHEN 'song' THEN (SELECT COUNT(*) FROM song_user_state h
                                WHERE h.user_id = :viewer AND h.hidden = 1 AND {{ALIVE_SONG}})
             ELSE 0 END) END
         - CASE x.partner_kind WHEN 'photo_set' THEN
             (SELECT COUNT(*) FROM photo_set_deleting dx
               WHERE {{ALIVE_DELETING_SET}}
                 AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM photo_set_user_state h
                       WHERE h.photo_set_id = dx.photo_set_id AND h.user_id = :viewer
                         AND h.hidden = 1)))
           ELSE 0 END
    FROM page s
    CROSS JOIN {{PARTNERS}} x
      ON x.user_id = :viewer AND x.kind = :kind AND x.object_id = s.id
   WHERE :kind != 'site' AND x.partner_kind NOT IN ('username', 'site')
  UNION ALL
  SELECT s.id, 'loop', COUNT(*)
    FROM page s
    CROSS JOIN loop_tags lt INDEXED BY ix_loop_tags_tag ON lt.tag_id = s.id
    CROSS JOIN {{KEPT_LOOPS}} ec
      ON ec.user_id = :viewer AND ec.kind = 'loop' AND ec.object_id = lt.loop_id
   WHERE :kind = 'tag'
     AND CASE WHEN :reveal = 1 THEN ec.permitted ELSE ec.permitted - ec.concealed END > 0
     AND NOT {{ALIVE_TAG_LOOP}}
     AND {{TAG_LOOP_SHOWN}}
   GROUP BY s.id
  UNION ALL
  SELECT s.id, s.kind, COUNT(*)
    FROM own s
   WHERE s.kind != 'site'
     AND {{OWN_NOT_GOING}}
     AND (:reveal_named = 1 OR NOT (CASE s.kind
     WHEN 'person' THEN EXISTS (SELECT 1 FROM person_user_state h
                                 WHERE h.person_id = s.partner AND h.user_id = :viewer
                                   AND h.hidden = 1)
     WHEN 'collection' THEN EXISTS (SELECT 1 FROM collection_user_state h
                                     WHERE h.collection_id = s.partner AND h.user_id = :viewer
                                       AND h.hidden = 1)
     ELSE EXISTS (SELECT 1 FROM photo_set_user_state h
                   WHERE h.photo_set_id = s.partner AND h.user_id = :viewer AND h.hidden = 1)
     END))
     AND NOT (CASE s.kind
     WHEN 'person' THEN {{ALIVE_OWN_PERSON}}
     WHEN 'collection' THEN {{ALIVE_OWN_COLLECTION}}
     ELSE {{ALIVE_OWN_PHOTO_SET}} END)
   GROUP BY s.id, s.kind
),
taken(id, kind, n) AS (
  SELECT s.id, 'loop', -COUNT(*)
    FROM page s
    CROSS JOIN {{CARD_THEN_LOOP}} p
      ON p.user_id = :viewer AND p.kind_a = :kind AND p.id_a = s.id AND p.kind_b = 'loop'
   WHERE :is_admin = 0 AND :kind != 'site'
     AND CASE WHEN :reveal = 1 THEN p.permitted ELSE p.permitted - p.concealed END > 0
     AND NOT {{PAIRED_LOOP_SHOWN}}
   GROUP BY s.id
  UNION ALL
  SELECT s.id, 'collection', -COUNT(*)
    FROM page s
    CROSS JOIN {{CARD_THEN_COLLECTION}} p
      ON p.user_id = :viewer AND p.kind_a = :kind AND p.id_a = s.id AND p.kind_b = 'collection'
   WHERE :kind != 'site'
     AND CASE WHEN :reveal = 1 THEN p.permitted ELSE p.permitted - p.concealed END > 0
     AND {{FOREIGN_B}}
     AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM collection_user_state h
                                            WHERE h.collection_id = p.id_b AND h.user_id = :viewer
                                              AND h.hidden = 1))
   GROUP BY s.id
  UNION ALL
  SELECT s.id, 'collection', -COUNT(*)
    FROM page s
    CROSS JOIN {{COLLECTION_THEN_CARD}} p
      ON p.user_id = :viewer AND p.kind_b = :kind AND p.id_b = s.id AND p.kind_a = 'collection'
   WHERE :kind != 'site'
     AND CASE WHEN :reveal = 1 THEN p.permitted ELSE p.permitted - p.concealed END > 0
     AND {{FOREIGN_A}}
     AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM collection_user_state h
                                            WHERE h.collection_id = p.id_a AND h.user_id = :viewer
                                              AND h.hidden = 1))
   GROUP BY s.id
  UNION ALL
  SELECT s.id, 'person', -COUNT(*)
    FROM ({{GOING_PERSON}}) g
    CROSS JOIN page s
   WHERE :kind != 'site'
     AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM person_user_state h
                                            WHERE h.person_id = g.id AND h.user_id = :viewer
                                              AND h.hidden = 1))
     AND {{ALIVE_GOING_PERSON}}
   GROUP BY s.id
  UNION ALL
  SELECT s.id, 'song', -COUNT(*)
    FROM ({{GOING_SONG}}) g
    CROSS JOIN page s
   WHERE :kind != 'site'
     AND (:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM song_user_state h
                                            WHERE h.song_id = g.id AND h.user_id = :viewer
                                              AND h.hidden = 1))
     AND {{ALIVE_GOING_SONG}}
   GROUP BY s.id
),
within(id, kind, n) AS (
  SELECT s.id, 'sites_within', COUNT(*)
    FROM page s
    CROSS JOIN sites ch ON ch.parent_id = s.id
   WHERE :kind = 'site'
     AND {{CHILD_NOT_GOING}}
     AND (:reveal_named = 1 OR NOT {{SITE_CONCEALED_CHILD}})
     AND (:is_admin = 1 OR EXISTS (
           SELECT 1 FROM {{KEPT_CHILD}} ec
            WHERE ec.user_id = :viewer AND ec.kind = 'site' AND ec.object_id = ch.id
              AND ec.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE ec.concealed END > 0))
   GROUP BY s.id
)
SELECT id, kind, SUM(n) AS n
  FROM (SELECT id, kind, n FROM counted UNION ALL SELECT id, kind, n FROM stored
        UNION ALL SELECT id, kind, n FROM within UNION ALL SELECT id, kind, n FROM taken)
 GROUP BY id, kind
""",
    OWED_CARDS=owed_to_cards(PAIRS_OF_CARDS),
    USERNAME_FIRST=kept_counts(
        CountsOf.PAIR, *FILES, reader=":viewer", kind_a="'username'", card="a"
    ),
    USERNAME_SECOND=kept_counts(
        CountsOf.PAIR, *FILES, reader=":viewer", kind_b="'username'", card="b"
    ),
    CARD_THEN_USERNAME=kept_counts(
        CountsOf.PAIR, *FILES, reader=":viewer", kind_a=":kind", kind_b="'username'", card="a"
    ),
    USERNAME_THEN_CARD=kept_counts(
        CountsOf.PAIR, *FILES, reader=":viewer", kind_a="'username'", kind_b=":kind", card="b"
    ),
    CARD_THEN_LOOP=kept_counts(
        CountsOf.PAIR, *FILES, reader=":viewer", kind_a=":kind", kind_b="'loop'", card="a"
    ),
    CARD_THEN_COLLECTION=kept_counts(
        CountsOf.PAIR, *FILES, reader=":viewer", kind_a=":kind", kind_b="'collection'", card="a"
    ),
    COLLECTION_THEN_CARD=kept_counts(
        CountsOf.PAIR, *FILES, reader=":viewer", kind_a="'collection'", kind_b=":kind", card="b"
    ),
    PARTNERS=kept_counts(
        CountsOf.PARTNERS, "permitted", "shown", reader=":viewer", kind=":kind", card=""
    ),
    KEPT_LOOPS=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'loop'"),
    KEPT_CHILD=any_shown("site", reader=":viewer"),
    SITE_REACH=SITE_REACH,
    A_USERNAME_SHOWS_ITS_PERSON=_A_USERNAME_SHOWS_ITS_PERSON.format(u="ac"),
    SITE_CONCEALED_PARTNER=SITE_CONCEALED.format(site="r.partner"),
    SITE_CONCEALED_CHILD=SITE_CONCEALED.format(site="ch.id"),
    ALIVE_PERSON=_ALIVE_PAIR.format(partner_kind="person", partner="h.person_id"),
    ALIVE_TAG=_ALIVE_PAIR.format(partner_kind="tag", partner="h.tag_id"),
    ALIVE_COLLECTION=_ALIVE_PAIR.format(partner_kind="collection", partner="h.collection_id"),
    ALIVE_PHOTO_SET=_ALIVE_PAIR.format(partner_kind="photo_set", partner="h.photo_set_id"),
    ALIVE_DELETING_SET=_ALIVE_PAIR.format(partner_kind="photo_set", partner="dx.photo_set_id"),
    OWN_SET_STANDS=not_being_deleted("ot.photo_set_id"),
    REACHED_SET_STANDS=not_being_deleted("r.partner"),
    ALIVE_SONG=_ALIVE_PAIR.format(partner_kind="song", partner="h.song_id"),
    ALIVE_TAG_LOOP=_ALIVE_PAIR.format(partner_kind="loop", partner="lt.loop_id"),
    PAIRED_LOOP_SHOWN=loop_id_shown("p.id_b"),
    REACHED_LOOP_SHOWN=loop_id_shown("r.partner"),
    TAG_LOOP_SHOWN=loop_id_shown("lt.loop_id"),
    FOREIGN_REACHED=foreign_shelf("r.partner"),
    FOREIGN_A=foreign_shelf("p.id_a"),
    FOREIGN_B=foreign_shelf("p.id_b"),
    OWN_PERSON=tag_shows("person", "ot.person_id"),
    OWN_SITE=tag_shows("site", "ot.site_id"),
    OWN_COLLECTION=tag_shows("collection", "ot.collection_id"),
    OWN_PHOTO_SET=tag_shows("photo_set", "ot.photo_set_id"),
    ALIVE_OWN_PERSON=_ALIVE_PAIR.format(partner_kind="person", partner="s.partner"),
    ALIVE_OWN_COLLECTION=_ALIVE_PAIR.format(partner_kind="collection", partner="s.partner"),
    ALIVE_OWN_PHOTO_SET=_ALIVE_PAIR.format(partner_kind="photo_set", partner="s.partner"),
    REACHED_NOT_GOING=not_going("r.kind", "r.partner"),
    OWN_NOT_GOING=not_going("s.kind", "s.partner"),
    CHILD_NOT_GOING=not_going("'site'", "ch.id"),
    GOING_PERSON=going("'person'"),
    GOING_SONG=going("'song'"),
    ALIVE_GOING_PERSON=_ALIVE_PAIR.format(partner_kind="person", partner="g.id"),
    ALIVE_GOING_SONG=_ALIVE_PAIR.format(partner_kind="song", partner="g.id"),
)


def card_counts_query() -> str:
    return _CARD_COUNTS
