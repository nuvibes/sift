# SPDX-License-Identifier: AGPL-3.0-or-later
"""The downloads tables as version 30 had them, written out: the oldest shape a library may hold."""

from __future__ import annotations

DOWNLOADS_AT_30 = """
CREATE TABLE downloads (
  id             TEXT PRIMARY KEY,
  url            TEXT NOT NULL,
  url_hash       TEXT NOT NULL,
  state          TEXT NOT NULL DEFAULT 'queued'
                 CHECK(state IN ('queued','running','paused','done','duplicate','failed','skipped',
                                 'canceled','quarantined')),
  dest_folder_id TEXT REFERENCES folders(id) ON DELETE SET NULL,
  site           TEXT,
  username       TEXT,
  asset_id       TEXT REFERENCES assets(id) ON DELETE SET NULL,
  error          TEXT,
  created_at     INTEGER NOT NULL,
  error_code     TEXT,
  error_tier     INTEGER,
  via            TEXT,
  finished_at    INTEGER,
  filename       TEXT,
  aimed_kind     TEXT,
  aimed_id       TEXT,
  aimed_by       TEXT,
  job_id         TEXT REFERENCES jobs(id) ON DELETE SET NULL,
  hidden_at      INTEGER,
  via_address    TEXT,
  folder_id      TEXT,
  username_from  TEXT CHECK(username_from IN ('address','resolver','page')),
  remember       INTEGER CHECK(remember IN (0,1)),
  seen_at        INTEGER
)
"""

ITEMS_AT_30 = """
CREATE TABLE download_items (
  url_hash   TEXT NOT NULL,
  media_key  TEXT NOT NULL,
  asset_id   TEXT REFERENCES assets(id) ON DELETE SET NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (url_hash, media_key)
)
"""
