# SPDX-License-Identifier: AGPL-3.0-or-later
"""Version 53's table: the addresses Sift asks for a newer facial fingerprints file.

The address itself is sealed in the secrets table (`secret_id`), since a link can carry a token;
only its host is kept in the clear, for the row on screen. `pack_id` is the file it brought,
cleared when that file is removed. `etag` and `modified` are what the address last said about the
file, sent back so an unchanged file costs one small answer.
"""

from __future__ import annotations

_CREATE_SUBSCRIPTIONS = """
CREATE TABLE IF NOT EXISTS face_subscriptions (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  host       TEXT NOT NULL,
  secret_id  TEXT NOT NULL,
  pack_id    TEXT REFERENCES face_packs(id) ON DELETE SET NULL,
  paused     INTEGER NOT NULL DEFAULT 0,
  etag       TEXT,
  modified   TEXT,
  checked_at INTEGER,
  outcome    TEXT CHECK(outcome IN ('unchanged','updated','refused')),
  said       TEXT,
  fresh      INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
)
"""

_SUBSCRIPTIONS_BY_PACK = (
    "CREATE INDEX IF NOT EXISTS ix_face_subscriptions_pack ON face_subscriptions(pack_id)"
)

#: The statements version 53 runs, on a new library and on one brought up to it alike.
SUBSCRIPTIONS_53 = (_CREATE_SUBSCRIPTIONS, _SUBSCRIPTIONS_BY_PACK)
