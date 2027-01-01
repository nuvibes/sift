# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

_CREATE_ANSWERS = """
CREATE TABLE IF NOT EXISTS face_pair_answers (
  id              TEXT PRIMARY KEY,
  person_id       TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  other_person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  answer          TEXT NOT NULL CHECK(answer IN ('different')),
  user_id         TEXT REFERENCES users(id) ON DELETE SET NULL,
  answered_at     INTEGER NOT NULL,
  UNIQUE (person_id, other_person_id),
  CHECK (person_id < other_person_id)
)
"""

_ANSWERS_BY_OTHER = (
    "CREATE INDEX IF NOT EXISTS ix_face_pair_answers_other ON face_pair_answers(other_person_id)"
)
_ANSWERS_BY_USER = (
    "CREATE INDEX IF NOT EXISTS ix_face_pair_answers_user ON face_pair_answers(user_id)"
)

PAIRS_56 = (_CREATE_ANSWERS, _ANSWERS_BY_OTHER, _ANSWERS_BY_USER)
