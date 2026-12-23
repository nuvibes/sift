# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a folder or a library folder is in a viewer's Hidden: the one rule, as SQL.

A folder is held by its own hide, by a folder above it and by its library folder. Each fragment
binds `:viewer` and names the id through `{{FOLDER}}` or `{{ROOT}}`.
"""

from __future__ import annotations

ROOT_HELD = """EXISTS (SELECT 1 FROM root_user_state s
         WHERE s.user_id = :viewer AND s.root_id = {{ROOT}} AND s.hidden = 1)"""

FOLDER_HELD = """EXISTS (SELECT 1 FROM folder_user_state s
         JOIN folder_ancestry an ON an.ancestor_id = s.folder_id
         WHERE s.user_id = :viewer AND s.hidden = 1 AND an.folder_id = {{FOLDER}})
     OR EXISTS (SELECT 1 FROM folders f JOIN root_user_state s ON s.root_id = f.root_id
         WHERE f.id = {{FOLDER}} AND s.user_id = :viewer AND s.hidden = 1)"""
