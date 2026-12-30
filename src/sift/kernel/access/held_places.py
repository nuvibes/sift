# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a folder, a library folder or a thing no longer there is in a viewer's Hidden: the one
rule, as SQL.

A folder is held by its own hide, by a folder above it and by its library folder. Each fragment
binds `:viewer` and names the id through `{{FOLDER}}` or `{{ROOT}}`.
"""

from __future__ import annotations

from sift.kernel.sql_splice import splice

ROOT_HELD = """EXISTS (SELECT 1 FROM root_user_state s
         WHERE s.user_id = :viewer AND s.root_id = {{ROOT}} AND s.hidden = 1)"""

FOLDER_HELD = """EXISTS (SELECT 1 FROM folder_user_state s
         JOIN folder_ancestry an ON an.ancestor_id = s.folder_id
         WHERE s.user_id = :viewer AND s.hidden = 1 AND an.folder_id = {{FOLDER}})
     OR EXISTS (SELECT 1 FROM folders f JOIN root_user_state s ON s.root_id = f.root_id
         WHERE f.id = {{FOLDER}} AND s.user_id = :viewer AND s.hidden = 1)"""

#: Whether the viewer has any folder or library folder in Hidden.
ANY_HELD = """(EXISTS (SELECT 1 FROM folder_user_state af WHERE af.user_id = :viewer AND af.hidden = 1)
     OR EXISTS (SELECT 1 FROM root_user_state ar WHERE ar.user_id = :viewer AND ar.hidden = 1))"""

#: Whether the viewer has any whole library folder in Hidden, by itself or by its top folder.
_ANY_ROOT_HELD = """(EXISTS (SELECT 1 FROM root_user_state wr WHERE wr.user_id = :viewer AND wr.hidden = 1)
     OR EXISTS (SELECT 1 FROM folder_user_state wf JOIN folders wt ON wt.id = wf.folder_id
         WHERE wf.user_id = :viewer AND wf.hidden = 1 AND wt.rel_path = ''))"""

# A file's folder known by its path alone, `said.root_id` NULL where its library folder is not
# known. What cannot be told is held: a folder no longer there, while the viewer hides a folder it
# may have been in, and a library folder not known, while the viewer hides one.
# CROSS JOIN pins the few library folders first, so a folder is sought and never walked to.
_PATH_HELD = splice(
    """(EXISTS (SELECT 1 FROM library_roots lr
              CROSS JOIN folders at ON at.root_id = lr.id AND at.rel_path = said.folder
             WHERE (said.root_id IS NULL OR lr.id = said.root_id) AND ({{AT_HELD}}))
     OR (said.root_id IS NULL AND {{ANY_ROOT_HELD}})
     OR (NOT EXISTS (SELECT 1 FROM library_roots lr
                       CROSS JOIN folders at ON at.root_id = lr.id AND at.rel_path = said.folder
                      WHERE said.root_id IS NULL OR lr.id = said.root_id)
         AND (EXISTS (SELECT 1 FROM root_user_state s
                       WHERE s.user_id = :viewer AND s.root_id = said.root_id AND s.hidden = 1)
              OR EXISTS (SELECT 1 FROM folder_user_state s JOIN folders h ON h.id = s.folder_id
                          WHERE s.user_id = :viewer AND s.hidden = 1
                            AND (said.root_id IS NULL OR h.root_id = said.root_id)))))""",
    AT_HELD=splice(FOLDER_HELD, FOLDER="at.id"),
    ANY_ROOT_HELD=_ANY_ROOT_HELD,
)

#: A path under a library folder sits in a folder this viewer keeps in Hidden.
PATH_UNDER_HIDDEN = """EXISTS (SELECT 1 FROM folder_user_state s
         JOIN folders h ON h.id = s.folder_id
         WHERE s.user_id = :viewer AND s.hidden = 1 AND h.root_id = {{ROOT}}
           AND (h.rel_path = ''
                OR substr({{PATH}}, 1, length(h.rel_path) + 1) = h.rel_path || '/'))"""

#: The file at a path under a library folder is one this viewer keeps in Hidden.
PATH_FILE_CONCEALED = """EXISTS (SELECT 1 FROM asset_locations l
         JOIN viewer_assets v ON v.asset_id = l.asset_id AND v.user_id = :viewer
         WHERE l.root_id = {{ROOT}} AND l.rel_path = {{PATH}} AND v.concealed = 1)"""

#: The queues whose receipts may say a file by its path in words: extra copies, skipped files.
PATH_QUEUES = "('copies', 'skipped')"

# The paths such a receipt keeps: its file's, or each it lists, and for an extra copy deleted
# before the payload kept one, the path its words open with.
_RECEIPT_HELD = splice(
    """CASE WHEN NOT json_valid(d.payload) THEN 1 ELSE EXISTS (
        SELECT 1 FROM (
          SELECT kept.root_id AS root_id,
                 rtrim(rtrim(kept.path, replace(kept.path, '/', '')), '/') AS folder
            FROM (SELECT json_extract(d.payload, '$.root_id') AS root_id,
                         COALESCE(json_extract(d.payload, '$.rel_path'),
                                  CASE WHEN json_extract(d.payload, '$.location_id') IS NOT NULL
                                       THEN substr(d.detail, 1, instr(
                                              d.detail || ' was deleted from your disk',
                                              ' was deleted from your disk') - 1) END) AS path
                  UNION ALL
                  SELECT json_extract(d.payload, '$.roots[' || listed.key || ']'), listed.value
                    FROM json_each(d.payload, '$.files') listed) kept
           WHERE kept.path IS NOT NULL) said
         WHERE {{PATH_HELD}})
      AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects sf
                        JOIN folders st ON st.id = sf.subject_id
                       WHERE sf.decision_id = d.id AND sf.kind = 'folder') END""",
    PATH_HELD=_PATH_HELD,
)

# Any other act naming a folder no longer there: held by the folder in Hidden its name or its words
# say it was under. One that went from a Hidden is held by its own record (`gone_held`), which the
# read asks of every thing an act names, so a library folder in Hidden holds no other folder's act.
_GONE_HELD = """EXISTS (
        SELECT 1 FROM (SELECT gs.subject_id AS id, gs.name AS name
                         FROM workbench_decision_subjects gs
                        WHERE gs.decision_id = d.id AND gs.kind = 'folder'
                       UNION ALL
                       SELECT d.object_id, d.object_name WHERE d.object_kind = 'folder') lost
         WHERE NOT EXISTS (SELECT 1 FROM folders gf WHERE gf.id = lost.id)
           AND EXISTS (SELECT 1 FROM folder_user_state s JOIN folders h ON h.id = s.folder_id
                        WHERE s.user_id = :viewer AND s.hidden = 1 AND h.rel_path <> ''
                          AND instr(' ' || COALESCE(lost.name, '') || ' ' || d.title || ' '
                                    || d.detail, ' ' || h.rel_path || '/') > 0))"""

#: Whether the act `d` says a folder in the viewer's Hidden that no row it names still holds.
UNPLACED_HELD = splice(
    """({{ANY_HELD}} AND CASE WHEN d.queue IN {{PATH_QUEUES}} THEN {{RECEIPT_HELD}}
     ELSE {{GONE_HELD}} END)""",
    ANY_HELD=ANY_HELD,
    PATH_QUEUES=PATH_QUEUES,
    RECEIPT_HELD=_RECEIPT_HELD,
    GONE_HELD=_GONE_HELD,
)

_GONE_HELD_FROM = """EXISTS (SELECT 1 FROM gone_from_hidden went
          WHERE went.user_id = :viewer AND went.kind = {{KIND}} AND went.thing_id = {{THING}}
            AND went.held = 1)"""


def gone_held(kind: str, thing: str) -> str:
    """Whether the viewer's Hidden held a thing no longer there as it went, or may have, where that
    was not kept (`gone_from_hidden`). `kind` and `thing` are SQL."""
    return splice(_GONE_HELD_FROM, KIND=kind, THING=thing)


#: Whether a gone thing is held still: through one of its holders, or for good with none beside it.
STILL_HELD = """COALESCE((SELECT MAX(t.holds) FROM gone_held_through t
                     WHERE t.user_id = {{GONE}}.user_id AND t.kind = {{GONE}}.kind
                       AND t.thing_id = {{GONE}}.thing_id), 1)"""

#: A file whose every library folder was removed: on record, and in no place anybody can see.
STRANDED = "EXISTS (SELECT 1 FROM placeless_assets lone WHERE lone.asset_id = {{FILE}})"

# What its delete would hold, asked while it is on record.
_STRANDED_HELD = """(EXISTS (SELECT 1 FROM gone_from_hidden went
          WHERE went.user_id = :viewer AND went.kind = 'asset' AND went.thing_id = {{FILE}}
            AND CASE WHEN went.known = 1 THEN {{STILL}}
                ELSE EXISTS (SELECT 1 FROM users p
                              WHERE p.id = went.user_id AND p.pin_hash IS NOT NULL) END)
     OR EXISTS (SELECT 1 FROM asset_user_state own
                 WHERE own.asset_id = {{FILE}} AND own.user_id = :viewer AND own.hidden = 1)
     OR EXISTS (SELECT 1 FROM viewer_assets has
                 WHERE has.asset_id = {{FILE}} AND has.user_id = :viewer AND has.concealed = 1))"""


def gone_file_held(file: str) -> str:
    """`gone_held` of a file, or of one with no place left."""
    return splice(
        "CASE WHEN {{STRANDED}} THEN {{STRANDED_HELD}} ELSE {{GONE_HELD}} END",
        STRANDED=splice(STRANDED, FILE=file),
        STRANDED_HELD=splice(_STRANDED_HELD, FILE=file, STILL=splice(STILL_HELD, GONE="went")),
        GONE_HELD=gone_held("'asset'", file),
    )


# `gone_file_said` in one read: the file's own row, whether it is in no place, and what was kept of
# it, each sought once. The same answers as "gone or in no place, and not `gone_file_held`"; one not
# known of is `held` by whether its User has a PIN, which the record keeps true (`gone_pin_set`).
_FILE_SAID = """(:admin = 1 AND EXISTS (
        SELECT 1 FROM users me
          LEFT JOIN assets there ON there.id = {{FILE}}
          LEFT JOIN placeless_assets lone ON lone.asset_id = {{FILE}}
          LEFT JOIN gone_from_hidden went
            ON went.user_id = :viewer AND went.kind = 'asset' AND went.thing_id = {{FILE}}
         WHERE me.id = :viewer AND (there.id IS NULL OR lone.asset_id IS NOT NULL)
           AND (:reveal = 1 OR NOT CASE
                 WHEN lone.asset_id IS NULL THEN COALESCE(went.held, 0) = 1
                 ELSE COALESCE(CASE WHEN went.known = 1 THEN {{STILL}} ELSE went.held END, 0) = 1
                      OR EXISTS (SELECT 1 FROM asset_user_state own
                                  WHERE own.asset_id = {{FILE}} AND own.user_id = :viewer
                                    AND own.hidden = 1)
                      OR EXISTS (SELECT 1 FROM viewer_assets has
                                  WHERE has.asset_id = {{FILE}} AND has.user_id = :viewer
                                    AND has.concealed = 1) END)))"""


def gone_file_said(file: str) -> str:
    """Whether an act may name a file as one no longer there, or in no place: to an admin, and with
    Hidden shut only one their Hidden does not hold."""
    return splice(_FILE_SAID, FILE=file, STILL=splice(STILL_HELD, GONE="went"))


# The same of a file already known to be in no place and to have no row of the viewer's.
_PLACELESS_SAID = """(:admin = 1 AND (:reveal = 1 OR NOT (
        EXISTS (SELECT 1 FROM gone_from_hidden went
                 WHERE went.user_id = :viewer AND went.kind = 'asset' AND went.thing_id = {{FILE}}
                   AND CASE WHEN went.known = 1 THEN {{STILL}} ELSE went.held END = 1)
        OR EXISTS (SELECT 1 FROM asset_user_state own
                    WHERE own.asset_id = {{FILE}} AND own.user_id = :viewer AND own.hidden = 1))))"""


def placeless_file_said(file: str) -> str:
    """`gone_file_said` of a file the statement has from `placeless_assets`, with no row of the
    viewer's: neither is asked again."""
    return splice(_PLACELESS_SAID, FILE=file, STILL=splice(STILL_HELD, GONE="went"))
