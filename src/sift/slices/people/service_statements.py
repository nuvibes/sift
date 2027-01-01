# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.alias_sources import alias_held
from sift.kernel.access.entity_facets import tag_seen
from sift.kernel.access.merging import staying
from sift.kernel.access.sites import site_address
from sift.kernel.sql_splice import splice

_USERNAME_FACTS = splice(
    "SELECT u.id AS id, u.number AS number, u.number_via AS via,"
    " u.number_agreed AS agreed, {{SITE_ADDRESS}} AS site_url, s.name AS site_name"
    " FROM usernames u LEFT JOIN sites s ON s.id = u.site_id WHERE u.id IN (?*)",
    SITE_ADDRESS=site_address("s"),
)


_INSERT_PERSON = """
INSERT INTO people (id, name, name_sort, notes, created_at, created_by_kind, created_by_user_id)
VALUES (?, ?, ?, ?, ?, 'user', ?)
RETURNING *
"""


_UPDATE_PERSON = "UPDATE people SET name = ?, name_sort = ?, notes = ? WHERE id = ? RETURNING *"


_UPDATE_PERSON_RECORD = """
UPDATE people
   SET disambiguation = ?, gender = ?, birth_date = ?, country = ?,
       ethnicity = ?, eye_color = ?, hair_color = ?, height_cm = ?, measurements = ?,
       breast_type = ?, career_start_year = ?, career_end_year = ?, tattoos = ?, piercings = ?,
       pmv_creator = ?
 WHERE id = ?
RETURNING *
"""


_PERSON_BY_ID = splice(
    """
SELECT p.*, COALESCE(h.hidden, 0) AS vault
  FROM people p
  LEFT JOIN person_user_state h ON h.person_id = p.id AND h.user_id = ?
 WHERE p.id = ? AND {{STAYS}}
""",
    STAYS=staying("'person'", "p.id"),
)


_AUTOMATIC_ON_ASSET = """
SELECT COALESCE(mg.keeping_id, ap.person_id) AS person_id,
       ap.source    AS source,
       (SELECT u.name
          FROM asset_usernames au
          JOIN usernames u ON u.id = au.username_id
         WHERE au.asset_id = ap.asset_id
           AND u.person_id = ap.person_id
           AND u.name <> ''
         ORDER BY COALESCE(u.name_sort, u.name), u.id
         LIMIT 1) AS username
  FROM asset_people ap
  LEFT JOIN merging mg ON mg.kind = 'person' AND mg.losing_id = ap.person_id
 WHERE ap.asset_id = ? AND ap.source IS NOT NULL AND COALESCE(mg.keeping_id, 'kept') <> ''
   AND (mg.keeping_id IS NULL
        OR NOT EXISTS (SELECT 1 FROM asset_people own
                        WHERE own.asset_id = ap.asset_id AND own.person_id = mg.keeping_id))
"""


_PEOPLE_OF_ASSET = """
SELECT p.*, COALESCE(h.hidden, 0) AS vault
  FROM people p
  LEFT JOIN person_user_state h ON h.person_id = p.id AND h.user_id = ?
 WHERE p.id IN (
       SELECT COALESCE(mg.keeping_id, ap.person_id)
         FROM asset_people ap
         LEFT JOIN merging mg ON mg.kind = 'person' AND mg.losing_id = ap.person_id
        WHERE ap.asset_id = ?)
 ORDER BY COALESCE(p.name_sort, p.name) ASC, p.id ASC
"""


_SET_PERSON_VAULT = """
INSERT INTO person_user_state (person_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(person_id, user_id) DO UPDATE SET
    hidden     = excluded.hidden,
    hidden_at  = excluded.hidden_at,
    updated_at = excluded.updated_at
"""


_REFUSED_ON = (
    "SELECT asset_id, refused_at FROM asset_person_refusals WHERE person_id = ?"
    " AND asset_id IN (SELECT value FROM json_each(?))"
)
_ASSIGN_PERSON = (
    "INSERT OR IGNORE INTO asset_people (asset_id, person_id, decided_at) VALUES (?, ?, ?)"
)


_INSERT_ALIAS = """
INSERT INTO people_aliases (id, person_id, alias, alias_sort, added_at) VALUES (?, ?, ?, ?, ?)
ON CONFLICT DO NOTHING
RETURNING *
"""


_DELETE_ALIAS = (
    "DELETE FROM people_aliases WHERE id = ? AND person_id = ? RETURNING id, alias, merged_from"
)


_ALIASES_OF_PERSON = splice(
    """
SELECT al.id, al.person_id, al.alias FROM people_aliases al
 WHERE al.person_id = :person AND NOT {{HELD}}
 ORDER BY COALESCE(al.alias_sort, al.alias) ASC, al.id ASC
""",
    HELD=alias_held("person", "al"),
)


_INSERT_LINK = """
INSERT INTO people_links (id, person_id, url, site_id, label, created_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(person_id, url) DO NOTHING
RETURNING *
"""


_DELETE_LINK = "DELETE FROM people_links WHERE id = ? AND person_id = ? RETURNING id, url"


_INSERT_SITE_LINK = """
INSERT INTO site_links (id, site_id, url, label, created_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(site_id, url) DO NOTHING
RETURNING *
"""


_DELETE_SITE_LINK = "DELETE FROM site_links WHERE id = ? AND site_id = ? RETURNING id"


_LINKS_OF_SITE = """
SELECT * FROM site_links WHERE site_id = ? ORDER BY id ASC
"""


_CLEAR_SITE_LINKS = "DELETE FROM site_links WHERE site_id = ?"


_SITE_BY_ID = splice(
    """
SELECT p.*, COALESCE(h.hidden, 0) AS vault, {{SITE_ADDRESS}} AS site_url
  FROM sites p
  LEFT JOIN site_user_state h ON h.site_id = p.id AND h.user_id = :viewer
 WHERE p.id = :site_id AND {{STAYS}}
""",
    STAYS=staying("'site'", "p.id"),
    SITE_ADDRESS=site_address("p"),
)


_SITE_NAME = "SELECT name FROM sites WHERE id = ?"


_UPDATE_SITE = "UPDATE OR IGNORE sites SET name = ?, name_sort = ? WHERE id = ? RETURNING *"


_SET_SITE_VAULT = """
INSERT INTO site_user_state (site_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(site_id, user_id) DO UPDATE SET
    hidden     = excluded.hidden,
    hidden_at  = excluded.hidden_at,
    updated_at = excluded.updated_at
"""


_SET_PERSON_FAVORITE = """
INSERT INTO person_user_state (person_id, user_id, favorite, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(person_id, user_id) DO UPDATE SET
    favorite   = excluded.favorite,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""


_SET_PERSON_RATING = """
INSERT INTO person_user_state (person_id, user_id, rating, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(person_id, user_id) DO UPDATE SET
    rating     = excluded.rating,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""


_SET_SITE_FAVORITE = """
INSERT INTO site_user_state (site_id, user_id, favorite, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(site_id, user_id) DO UPDATE SET
    favorite   = excluded.favorite,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""


_SET_SITE_RATING = """
INSERT INTO site_user_state (site_id, user_id, rating, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(site_id, user_id) DO UPDATE SET
    rating     = excluded.rating,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""


_TAG_PERSON = "INSERT OR IGNORE INTO person_tags (person_id, tag_id, added_at) VALUES (?, ?, ?)"


_UNTAG_PERSON = "DELETE FROM person_tags WHERE person_id = ? AND tag_id = ?"


_TAG_SITE = "INSERT OR IGNORE INTO site_tags (site_id, tag_id, added_at) VALUES (?, ?, ?)"


_UNTAG_SITE = "DELETE FROM site_tags WHERE site_id = ? AND tag_id = ?"


_TAGS_OF_PERSON = splice(
    """
SELECT t.* FROM tags t
  JOIN person_tags pt ON pt.tag_id = t.id
 WHERE pt.person_id = :subject AND {{SHOWN}}
 ORDER BY COALESCE(t.name_sort, t.name) ASC, t.id ASC
""",
    SHOWN=tag_seen("t.id", "ts"),
)


_TAGS_OF_SITE = splice(
    """
SELECT t.* FROM tags t
  JOIN site_tags pt ON pt.tag_id = t.id
 WHERE pt.site_id = :subject AND {{SHOWN}}
 ORDER BY COALESCE(t.name_sort, t.name) ASC, t.id ASC
""",
    SHOWN=tag_seen("t.id", "ts"),
)


_SET_PERSON_COVER = (
    "UPDATE people SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL, cover_track_id = NULL"
    " WHERE id = ? RETURNING id, name"
)


_SET_SITE_COVER = (
    "UPDATE sites SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL WHERE id = ? RETURNING id, name"
)


_UPDATE_SITE_DETAILS = """
UPDATE sites SET notes = ? WHERE id = ? RETURNING *
"""


_INSERT_SITE_ALIAS = (
    "INSERT OR IGNORE INTO site_aliases (id, site_id, alias, alias_sort, added_at, merged_from)"
    " VALUES (?, ?, ?, ?, ?, ?)"
)


_SITE_ALIAS_MOMENTS = splice(
    "SELECT sa.alias, sa.added_at, sa.merged_from, {{HELD}} AS held"
    " FROM site_aliases sa WHERE sa.site_id = :site",
    HELD=alias_held("site", "sa"),
)


_CLEAR_SITE_ALIASES = "DELETE FROM site_aliases WHERE site_id = ?"


_SITE_ALIASES = splice(
    "SELECT sa.alias FROM site_aliases sa WHERE sa.site_id = :site AND NOT {{HELD}}"
    " ORDER BY COALESCE(sa.alias_sort, sa.alias), sa.id",
    HELD=alias_held("site", "sa"),
)


_SET_SITE_PARENT = "UPDATE sites SET parent_id = ? WHERE id = ?"


_SITE_PARENT = splice(
    """
SELECT parent.id AS id, parent.name AS name
  FROM sites child JOIN sites parent ON parent.id = child.parent_id
 WHERE child.id = ? AND {{STAYS}}
""",
    STAYS=staying("'site'", "parent.id"),
)


_UPDATE_USERNAME_DISPLAY_NAME = "UPDATE usernames SET display_name = ? WHERE id = ?"


_UPDATE_USERNAME_URL = "UPDATE usernames SET url = ? WHERE id = ?"


_SET_USERNAME_PERSON = "UPDATE usernames SET person_id = ? WHERE id = ? RETURNING person_id"


_PERSON_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM people WHERE id = ?"
)


_SITE_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM sites WHERE id = ?"
)


_USERNAME_NAME = "SELECT name, person_id FROM usernames WHERE id = ?"


_PEOPLE_AMONG = "SELECT * FROM people WHERE id IN (SELECT value FROM json_each(?))"


_ALIASES_OF_PEOPLE = """
SELECT person_id, alias FROM people_aliases
 WHERE person_id IN (SELECT value FROM json_each(?))
 ORDER BY person_id, COALESCE(alias_sort, alias) ASC, id ASC
"""


_LINKS_OF_PEOPLE = """
SELECT l.*, p.name AS site_name
  FROM people_links l
  LEFT JOIN sites p ON p.id = l.site_id
 WHERE l.person_id IN (SELECT value FROM json_each(?))
 -- ordered by the clock: not every link has an id Sift minted in order; the carry-over from
 ORDER BY l.person_id, l.created_at ASC, l.id ASC
"""


_TAGS_OF_PEOPLE = """
SELECT pt.person_id, t.name FROM tags t
  JOIN person_tags pt ON pt.tag_id = t.id
 WHERE pt.person_id IN (SELECT value FROM json_each(?))
 ORDER BY pt.person_id, COALESCE(t.name_sort, t.name) ASC, t.id ASC
"""


_USERNAMES_OF_PEOPLE = splice(
    """
SELECT u.person_id, u.name, u.url, p.name AS site_name
  FROM usernames u
  LEFT JOIN sites p ON p.id = u.site_id
 WHERE u.person_id IN (SELECT value FROM json_each(?)) AND {{STAYS}}
 ORDER BY u.person_id, COALESCE(p.name_sort, p.name), COALESCE(u.name_sort, u.name), u.id
""",
    STAYS=staying("'username'", "u.id"),
)


_FILE_UNDER_PERSON = """
INSERT INTO asset_people (asset_id, person_id, source, decided_at)
SELECT au.asset_id, ?, 'username', ?
  FROM asset_usernames au
 WHERE au.username_id = ?
ON CONFLICT(asset_id, person_id) DO NOTHING
"""


_UNFILE_FROM_PERSON = """
DELETE FROM asset_people
 WHERE person_id = ?
   AND source = 'username'
   AND asset_id IN (SELECT asset_id FROM asset_usernames WHERE username_id = ?)
"""


_FILINGS_OF_ASSET = splice(
    """
SELECT au.username_id AS username_id,
       au.source      AS source,
       u.name         AS username,
       u.person_id    AS person_id,
       p.id           AS site_id,
       p.name         AS site_name
  FROM asset_usernames au
  JOIN usernames u ON u.id = au.username_id
  LEFT JOIN merging mg ON mg.kind = 'site' AND mg.losing_id = u.site_id
  LEFT JOIN sites p ON p.id = COALESCE(mg.keeping_id, u.site_id)
 WHERE au.asset_id = ? AND {{STAYS}}
 ORDER BY COALESCE(p.name_sort, p.name), COALESCE(u.name_sort, u.name), u.id
""",
    STAYS=staying("'username'", "u.id"),
)


_UNFILE_ASSET_FROM_USERNAME = "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?"


_ASSETS_OF_PERSON = "SELECT asset_id FROM asset_people WHERE person_id = ?"


_ASSETS_OF_USERNAME = "SELECT asset_id FROM asset_usernames WHERE username_id = ?"


_ASSETS_OF_SITE = (
    "SELECT DISTINCT au.asset_id FROM asset_usernames au"
    " JOIN usernames u ON u.id = au.username_id"
    " WHERE u.site_id = ?"
)
