# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.sql_splice import splice

ROOT_HELD = """EXISTS (SELECT 1 FROM root_user_state s
         WHERE s.user_id = :viewer AND s.root_id = {{ROOT}} AND s.hidden = 1)"""

FOLDER_HELD = """EXISTS (SELECT 1 FROM folder_user_state s
         JOIN folder_ancestry an ON an.ancestor_id = s.folder_id
         WHERE s.user_id = :viewer AND s.hidden = 1 AND an.folder_id = {{FOLDER}})
     OR EXISTS (SELECT 1 FROM folders f JOIN root_user_state s ON s.root_id = f.root_id
         WHERE f.id = {{FOLDER}} AND s.user_id = :viewer AND s.hidden = 1)"""

ANY_HELD = """(EXISTS (SELECT 1 FROM folder_user_state af WHERE af.user_id = :viewer AND af.hidden = 1)
     OR EXISTS (SELECT 1 FROM root_user_state ar WHERE ar.user_id = :viewer AND ar.hidden = 1))"""

_ANY_ROOT_HELD = """(EXISTS (SELECT 1 FROM root_user_state wr WHERE wr.user_id = :viewer AND wr.hidden = 1)
     OR EXISTS (SELECT 1 FROM folder_user_state wf JOIN folders wt ON wt.id = wf.folder_id
         WHERE wf.user_id = :viewer AND wf.hidden = 1 AND wt.rel_path = ''))"""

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

PATH_UNDER_HIDDEN = """EXISTS (SELECT 1 FROM folder_user_state s
         JOIN folders h ON h.id = s.folder_id
         WHERE s.user_id = :viewer AND s.hidden = 1 AND h.root_id = {{ROOT}}
           AND (h.rel_path = ''
                OR substr({{PATH}}, 1, length(h.rel_path) + 1) = h.rel_path || '/'))"""

PATH_FILE_CONCEALED = """EXISTS (SELECT 1 FROM asset_locations l
         JOIN viewer_assets v ON v.asset_id = l.asset_id AND v.user_id = :viewer
         WHERE l.root_id = {{ROOT}} AND l.rel_path = {{PATH}} AND v.concealed = 1)"""

PATH_QUEUES = "('copies', 'skipped')"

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
    return splice(_GONE_HELD_FROM, KIND=kind, THING=thing)


STILL_HELD = """COALESCE((SELECT MAX(t.holds) FROM gone_held_through t
                     WHERE t.user_id = {{GONE}}.user_id AND t.kind = {{GONE}}.kind
                       AND t.thing_id = {{GONE}}.thing_id), 1)"""

STRANDED = "EXISTS (SELECT 1 FROM placeless_assets lone WHERE lone.asset_id = {{FILE}})"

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
    return splice(
        "CASE WHEN {{STRANDED}} THEN {{STRANDED_HELD}} ELSE {{GONE_HELD}} END",
        STRANDED=splice(STRANDED, FILE=file),
        STRANDED_HELD=splice(_STRANDED_HELD, FILE=file, STILL=splice(STILL_HELD, GONE="went")),
        GONE_HELD=gone_held("'asset'", file),
    )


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
    return splice(_FILE_SAID, FILE=file, STILL=splice(STILL_HELD, GONE="went"))


_PLACELESS_SAID = """(:admin = 1 AND (:reveal = 1 OR NOT (
        EXISTS (SELECT 1 FROM gone_from_hidden went
                 WHERE went.user_id = :viewer AND went.kind = 'asset' AND went.thing_id = {{FILE}}
                   AND CASE WHEN went.known = 1 THEN {{STILL}} ELSE went.held END = 1)
        OR EXISTS (SELECT 1 FROM asset_user_state own
                    WHERE own.asset_id = {{FILE}} AND own.user_id = :viewer AND own.hidden = 1))))"""


def placeless_file_said(file: str) -> str:
    return splice(_PLACELESS_SAID, FILE=file, STILL=splice(STILL_HELD, GONE="went"))
