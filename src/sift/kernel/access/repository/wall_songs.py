# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, kept_counts
from sift.kernel.access.merging import not_going
from sift.kernel.access.repository.walls import (
    _NOTHING,
    _cut,
    _filtered,
    _narrowed,
    _picked,
    _position,
    _position_in,
    _row_narrowed,
    _wall,
    _with_stored_counts,
    hidden_by,
    less_going,
    locked_tile,
    one_row,
    ordered,
    plain_total,
    shown,
)
from sift.kernel.sql_splice import splice

_VISIBLE_SONGS = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
counted(song_id, item_count, size_bytes, duration_ms) AS (
  SELECT sf.song_id, COUNT(*),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END), 0),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.duration_ms END), 0)
    FROM song_files sf
    CROSS JOIN viewer_assets v ON v.asset_id = sf.asset_id AND v.user_id = :viewer
    JOIN assets a ON a.id = sf.asset_id
   WHERE (:reveal = 1 OR v.concealed = 0)
     AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
   GROUP BY sf.song_id
),
whole(song_id, item_count, size_bytes, duration_ms) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = 'song'
)
SELECT sg.id, CASE WHEN {{LOCKED}} THEN '' ELSE sg.name END AS name,
       {{LOCKED}} AS locked, COALESCE(h.hidden, 0) AS vault, sg.created_at,
       CASE WHEN {{LOCKED}} THEN NULL ELSE sg.recording_id END AS recording_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE sg.notes END AS notes,
       CASE WHEN {{LOCKED}} THEN NULL ELSE (
         SELECT json_group_array(json_array(cr.id, cr.name))
           FROM (SELECT ar.id, ar.name FROM song_artists sa JOIN artists ar ON ar.id = sa.artist_id
                  WHERE sa.song_id = sg.id ORDER BY sa.position, ar.id) cr
       ) END AS artists,
       COALESCE(h.favorite, 0) AS favorite, h.rating AS rating,
       COALESCE(h.pinned, 0) AS pinned,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = sg.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN sg.cover_asset_id END AS cover_asset_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE sg.cover_upload_id END AS cover_upload_id,
       sg.cover_frame AS cover_frame,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = sg.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN sg.cover_at_ms END AS cover_at_ms,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN n.item_count ELSE w.item_count END, 0)
         AS item_count,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN n.size_bytes ELSE w.size_bytes END, 0)
         AS size_bytes,
       COUNT(*) OVER () AS total_count
  FROM songs sg
  LEFT JOIN counted n ON n.song_id = sg.id
  LEFT JOIN whole w ON w.song_id = sg.id
  LEFT JOIN song_user_state h ON h.song_id = sg.id AND h.user_id = :viewer
 WHERE (:song_id IS NULL OR sg.id = :song_id)
   AND (:prefix = '' OR (CASE WHEN {{SHOWN}} THEN (sg.name LIKE :like ESCAPE '\\'
        OR EXISTS (SELECT 1 FROM song_artists pa JOIN artists par ON par.id = pa.artist_id
                    WHERE pa.song_id = sg.id AND par.name LIKE :like ESCAPE '\\')) ELSE 0 END))
   AND (:reveal_named = 1 OR COALESCE(h.hidden, 0) = 0)
   AND {{NOT_GOING}}
   AND (:list_empty = 1 OR COALESCE(n.item_count, 0) > 0)
   AND NOT ({{LOCKED}} AND :prefix <> '')
   AND 1 = 1
   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.
 -- The wall's chosen order. Written out rather than shared: see the tag query above, which also
 ORDER BY COALESCE(h.pinned, 0) DESC,
          CASE :entity_sort WHEN 'favorite' THEN COALESCE(h.favorite, 0) END DESC,
          CASE :entity_sort WHEN 'rating' THEN COALESCE(h.rating, 0) END DESC,
          CASE :entity_sort WHEN 'name_az' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(sg.name_sort, sg.name) END END ASC NULLS LAST,
          CASE :entity_sort WHEN 'name_za' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(sg.name_sort, sg.name) END END DESC,
          CASE :entity_sort WHEN 'newest' THEN sg.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE sg.edited_at END END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN sg.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN sg.id END ASC,
          CASE :entity_sort WHEN 'artist' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE (
            SELECT COALESCE(ar.name_sort, ar.name) FROM song_artists sa
              JOIN artists ar ON ar.id = sa.artist_id
             WHERE sa.song_id = sg.id ORDER BY sa.position, ar.id LIMIT 1) END END ASC NULLS LAST,
          CASE :entity_sort WHEN 'largest' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.item_count ELSE w.item_count END, 0)
          END DESC,
          CASE :entity_sort WHEN 'smallest' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.item_count ELSE w.item_count END, 0)
          END ASC,
          CASE :entity_sort WHEN 'largest_total' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.size_bytes ELSE w.size_bytes END, 0)
          END DESC,
          CASE :entity_sort WHEN 'smallest_total' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.size_bytes ELSE w.size_bytes END, 0)
          END ASC,
          CASE :entity_sort WHEN 'longest_total' THEN
            NULLIF(CASE WHEN :count_narrowed = 1 THEN n.duration_ms ELSE w.duration_ms END, 0)
          END DESC NULLS LAST,
          CASE :entity_sort WHEN 'shortest_total' THEN
            NULLIF(CASE WHEN :count_narrowed = 1 THEN n.duration_ms ELSE w.duration_ms END, 0)
          END ASC NULLS LAST,
          CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(sg.name_sort, sg.name) END ASC NULLS LAST, sg.id ASC
 LIMIT :limit OFFSET :offset
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'song'"),
    LOCKED=locked_tile("song", "sg"),
    SHOWN=shown("song", "sg"),
    NOT_GOING=not_going("'song'", "sg.id"),
)

_SONGS = _wall(_VISIBLE_SONGS, "_VISIBLE_SONGS")

SONGS_POSITION = _position(_SONGS)
_SONGS_HEAD, _SONGS_ACCESS = _cut(_VISIBLE_SONGS, "_VISIBLE_SONGS")
_SONGS_STORED = _with_stored_counts(_VISIBLE_SONGS, "_VISIBLE_SONGS")
_SONGS_POSITION_STORED = _position(_wall(_SONGS_STORED, "_SONGS_STORED"))
_SONGS_PLAIN = ordered(
    plain_total(
        _SONGS_STORED,
        "_SONGS_STORED",
        "song",
        "songs",
        hidden_by("song_user_state", "song_id"),
        "song_user_state",
        adjust=less_going("song", "songs", hidden_by("song_user_state", "song_id")),
    ),
    "_SONGS_PLAIN",
)

SONG_BY_ID = one_row(_SONGS_STORED, "_SONGS_STORED", "song", "sg", "song_id")


def songs_query(where: str, rows: str = _NOTHING, *, plain: str | None = None) -> str:
    if not _narrowed(where):
        return _row_narrowed(
            _SONGS_PLAIN[plain] if plain and not _narrowed(rows) else _SONGS_STORED, rows
        )
    statement = _filtered(_SONGS_HEAD, _SONGS_ACCESS, where)
    return _row_narrowed(_picked(statement, "song_files sf", where), rows)


def songs_position(where: str = _NOTHING, rows: str = _NOTHING) -> str:
    return _position_in(SONGS_POSITION, _SONGS_POSITION_STORED, where, rows)
