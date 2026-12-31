# SPDX-License-Identifier: AGPL-3.0-or-later
"""More areas of the statement ledger's walk (`statement_asks`): the Usernames, Downloads and Sift
Swap pages, with a row of each for every so many files.

Not asked: a swap under way, which needs another computer, and a creator's picture, a file.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping

from sift.kernel.access import ENTITY_SORT_KEYS
from sift.slices.download.service_listing import DOWNLOAD_SHOWS, DOWNLOAD_SORTS
from sift.slices.swap.requests import KEPT
from sift.testing.fixture_library import FixtureLibrary

#: Who asks, what the ask is called, and its path.
Read = tuple[str, str, str]

_PAGE = "limit=50&offset=0"
#: A row for each so many files, so each list grows with the library.
_EVERY = 50
#: Later than the walk's own clock, so a request waits and none is let go as too old.
_FAR = 4_000_000_000

_DOWNLOADED = """
INSERT INTO downloads (id, url, url_hash, state, site, username, asset_id, created_at,
                       finished_at, filename, title, error)
SELECT 'D' || substr(a.id, 2), 'https://site' || (a.rowid / 50 % 7) || '.invalid/' || a.rowid,
       'h' || a.rowid, CASE a.rowid / 50 % 3 WHEN 0 THEN 'failed' ELSE 'done' END,
       'site' || (a.rowid / 50 % 7) || '.invalid', 'name' || (a.rowid / 50 % 20), a.id, a.rowid, a.rowid,
       'file' || a.rowid || '.mp4', 'Fixture ' || a.rowid,
       CASE a.rowid / 50 % 3 WHEN 0 THEN 'Fixture' END
  FROM assets a WHERE a.rowid % ? = 0 OR a.id = ?
"""
_PRODUCED = """
INSERT INTO download_items (url_hash, media_key, asset_id, created_at)
SELECT d.url_hash, 'k' || f.key, f.value, 0 FROM downloads d
  JOIN json_each(json_array(d.asset_id, ?, ?)) f
"""
_SWAPPED = """
INSERT INTO swap_sessions (id, role, state, peer_device, sent_files, sent_bytes, started_at,
                           ended_at)
SELECT 'W' || substr(a.id, 2), 'host', 'done', 'device' || (a.rowid / 50 % 20), 1, a.size_bytes, a.rowid,
       a.rowid + 1
  FROM assets a WHERE a.rowid % ? = 0 OR a.id = ?
"""
_RECEIPTS = (
    "INSERT INTO swap_receipts (session_id, written_at) SELECT id, ended_at FROM swap_sessions"
)
_PARTNERS = """
INSERT INTO swap_partners (device, name, first_at, last_at, swaps, last_session)
SELECT peer_device, 'Fixture ' || peer_device, MIN(started_at), MAX(ended_at), COUNT(*), MAX(id)
  FROM swap_sessions GROUP BY peer_device
"""
_ASKED = """
INSERT INTO swap_requests (id, user_id, asked_at, expires_at, state, session_id)
SELECT 'Q' || substr(a.id, 2), ?, ?, ?,
       CASE WHEN a.id = ? THEN 'waiting' ELSE 'approved' END,
       CASE WHEN a.id <> ? THEN 'W' || substr(a.id, 2) END
  FROM assets a WHERE a.rowid % ? = 0 OR a.id = ? ORDER BY a.id <> ?, a.rowid LIMIT ?
"""
_ASKED_FOR = """
INSERT INTO swap_request_files (request_id, asset_id)
SELECT r.id, f.asset_id FROM swap_requests r
  JOIN (SELECT asset_id FROM viewer_assets WHERE user_id = ? ORDER BY asset_id LIMIT 3) f
"""
_SENT = """
INSERT OR IGNORE INTO swap_sent (user_id, identity, session_id, sent_at)
SELECT ?, a.identity, 'W' || substr(a.id, 2), a.rowid
  FROM assets a WHERE a.identity IS NOT NULL
   AND (a.rowid % ? = 0 OR a.id IN (SELECT asset_id FROM swap_request_files))
"""

#: Three files with no place left, each out of a group of duplicates that goes on without it.
_LEFT = """
DELETE FROM asset_locations WHERE asset_id IN (
  SELECT p.asset_a FROM dedup_candidates p JOIN dedup_candidates q ON q.asset_a = p.asset_b
   WHERE p.asset_a NOT IN (SELECT value FROM json_each(?)) ORDER BY p.id LIMIT 3)
"""

#: This module's part of `statement_asks.OWED`.
OWED: Mapping[str, str] = {}


def _row(letter: str, lib: FixtureLibrary) -> str:
    """The row of one kind made for the walk's own file."""
    return letter + lib.asset[1:]


def seed(connection: sqlite3.Connection, lib: FixtureLibrary) -> None:
    """Downloads that ended, swaps that are over with what a guest asked for and was sent, and files
    whose library folder was removed."""
    chosen = (_EVERY, lib.asset)
    guest = lib.guests[0]
    connection.execute(_DOWNLOADED, chosen)
    connection.execute(_PRODUCED, (lib.video, lib.guest_asset))
    connection.execute(_SWAPPED, chosen)
    connection.execute(_RECEIPTS)
    connection.execute(_PARTNERS)
    connection.execute(_ASKED, (guest, _FAR, _FAR, lib.asset, lib.asset, *chosen, lib.asset, KEPT))
    connection.execute(_ASKED_FOR, (guest,))
    connection.execute(_SENT, (guest, _EVERY))
    asked = [lib.asset, lib.video, lib.guest_asset, *lib.press_files]
    connection.execute(_LEFT, (json.dumps(asked),))


def usernames(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """The Usernames page in each order, narrowed, typed into, and opened at one of them."""
    narrowed = {
        "typed": "q=handle_1",
        "of a Site": f"site_id={lib.site}",
        "of a person": f"person_id={lib.person}",
        "with nobody": "unattached=true",
        "from": "from=handle_1",
    }
    asked = {f"by {sort}": f"sort={sort}" for sort in ENTITY_SORT_KEYS} | narrowed
    return [
        (who, f"GET /api/usernames {label}", f"/api/usernames?{more}&{_PAGE}")
        for who in ("admin", "guest")
        for label, more in asked.items()
    ]


def downloads(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """The Downloads page past its opening one, and one download's row."""
    one = _row("D", lib)
    asked = {f"by {sort}": f"sort={sort}" for sort in DOWNLOAD_SORTS}
    asked |= {f"that are {show}": f"show={show}" for show in DOWNLOAD_SHOWS}
    asked |= {"typed": "q=file1", "of a site": "site=Site1"}
    found = [
        ("admin", f"GET /api/downloads {label}", f"/api/downloads?{more}&{_PAGE}")
        for label, more in asked.items()
    ]
    found += [
        (
            "admin",
            f"GET /api/downloads/facets {show}",
            f"/api/downloads/facets?facet=site&show={show}",
        )
        for show in DOWNLOAD_SHOWS
    ]
    return [
        *found,
        ("admin", "GET /api/downloads/place", f"/api/downloads/place?row={one}"),
        ("admin", "GET /api/downloads/{id}/files", f"/api/downloads/{one}/files"),
        ("admin", "GET /api/site-options", "/api/site-options"),
    ]


def swaps(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """Sift Swap: its past swaps, its partners, and what guests asked for and were sent."""
    page = "limit=20&offset=0"
    one, request = _row("W", lib), _row("Q", lib)
    return [
        ("admin", "GET /api/swap/past", f"/api/swap/past?{page}"),
        ("admin", "GET /api/swap/running", f"/api/swap/running?{page}"),
        ("admin", "GET /api/swap/partners", "/api/swap/partners"),
        ("admin", "GET /api/swap/partners/{id}/again", "/api/swap/partners/device1/again"),
        ("admin", "GET /api/swap/receipts/{id}", f"/api/swap/receipts/{one}"),
        ("admin", "GET /api/swap/sessions/{id}", f"/api/swap/sessions/{one}"),
        ("admin", "GET /api/swap/requests", f"/api/swap/requests?{page}"),
        ("guest", "GET /api/swap/requests/mine", f"/api/swap/requests/mine?{page}"),
        ("admin", "GET /api/swap/requests/{id}/files", f"/api/swap/requests/{request}/files"),
        ("admin", "GET /api/swap/requests/{id}/sent", f"/api/swap/requests/{request}/sent"),
        ("admin", "GET /api/swap/sent", f"/api/swap/sent?{page}"),
        ("admin", "GET /api/swap/sent/{guest}", f"/api/swap/sent/{lib.guests[0]}"),
        (
            "admin",
            "GET /api/swap/people/{id}/held-faces",
            f"/api/swap/people/{lib.person}/held-faces",
        ),
    ]


AREAS = (usernames, downloads, swaps)
