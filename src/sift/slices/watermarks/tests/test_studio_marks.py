# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Studio's address in a watermark: filed under the Studio's own name, the address kept as its
alias, and only ever the whole address."""

from __future__ import annotations

from pathlib import Path

import pytest

import sift.slices.download.schema
import sift.slices.workbench.schema  # noqa: F401 (registers the ledger a username is written to)
from sift.kernel.access.sites import host_key
from sift.kernel.audience import Audience
from sift.kernel.db import Database
from sift.slices.download.sources.registry import site_key
from sift.slices.watermarks import service as service_module
from sift.slices.watermarks import signatures
from sift.slices.watermarks.service import WatermarkService
from sift.slices.watermarks.store import Read
from sift.slices.watermarks.tests.test_filing import (
    AN_ASSET,
    ANOTHER,
    Receipts,
    _filed_under,
    _kept,
    _library,
    _service,
)

pytestmark = [pytest.mark.anyio]

NINE = [
    ("blacked.com", "Blacked"),
    ("blackedraw.com", "BlackedRaw"),
    ("vixen.com", "Vixen"),
    ("tushy.com", "Tushy"),
    ("tushyraw.com", "TushyRaw"),
    ("deeper.com", "Deeper"),
    ("slayed.com", "Slayed"),
    ("milfy.com", "Milfy"),
    ("wifey.com", "Wifey"),
]


async def _settle(service: WatermarkService, asset_id: str, lines: list[str]) -> None:
    mark = signatures.best_mark(lines)
    found = None
    if mark is not None:
        found = Read(
            text=mark.text,
            kind=mark.kind,
            site=mark.site or "",
            username=mark.username,
            confidence=0.99,
            frame_ms=0,
        )
    await service._settle(asset_id, "identity-" + asset_id, mark, found, [])


async def _aliases(database: Database, studio: str) -> list[str]:
    rows = await database.fetch_all(
        "SELECT a.alias FROM site_aliases a JOIN sites s ON s.id = a.site_id WHERE s.name = ?",
        (studio,),
    )
    return [str(row["alias"]) for row in rows]


@pytest.mark.parametrize(("host", "studio"), NINE)
async def test_each_studio_address_files_under_its_name_with_the_address_as_alias(
    tmp_path: Path, host: str, studio: str
) -> None:
    database = await _library(tmp_path)
    try:
        service = _service(database, Receipts())
        await _settle(service, AN_ASSET, ["Scene 4", host.upper()])
        assert await _filed_under(database) == [(AN_ASSET, studio, "")]
        assert await _aliases(database, studio) == [host]
        assert await _kept(database, AN_ASSET) == (host, signatures.STUDIO, studio)

        # Read again on another file: one Studio, one alias.
        await _settle(service, ANOTHER, [f"https://{host}/scenes"])
        assert [row["name"] for row in await database.fetch_all("SELECT name FROM sites")] == [
            studio
        ]
        assert await _aliases(database, studio) == [host]
    finally:
        await database.close()


@pytest.mark.parametrize(("host", "studio"), NINE)
def test_a_studio_is_keyed_as_a_download_from_its_address_is(host: str, studio: str) -> None:
    assert service_module._HOSTS[studio] == host
    assert host_key(host) == site_key(f"https://{host}/a-scene")


@pytest.mark.parametrize(
    "line",
    [
        "example.com",
        "notblacked.com",
        "www.blacked.com",
        "blacked.com.au",
        "blacked.co",
        "blacked.net",
        "tushy.comx",
        "vixen-com",
        "blackedcom",
        "BLACKED",
    ],
)
async def test_an_address_not_whole_in_the_table_files_nothing(tmp_path: Path, line: str) -> None:
    """A longer host, another ending or a near miss is another address, and no Studio."""
    assert signatures.mark_in(line) is None
    database = await _library(tmp_path)
    try:
        await _settle(_service(database, Receipts()), AN_ASSET, [line])
        assert await _filed_under(database) == []
        assert await database.fetch_all("SELECT id FROM sites") == []
    finally:
        await database.close()


def test_the_two_site_entries_read_as_they_did() -> None:
    assert signatures.SIGNATURES == (("OnlyFans", "onlyfans.com"), ("Fansly", "fansly.com"))
    for line, site, username in [
        ("onlyfans.com/someone", "OnlyFans", "someone"),
        ("FANSLY.COM/another_one", "Fansly", "another_one"),
    ]:
        mark = signatures.mark_in(line)
        assert mark is not None
        assert (mark.kind, mark.site, mark.username, mark.exact) == (
            signatures.SITE,
            site,
            username,
            True,
        )
    # A Site's address beside a Studio's on one frame: the Site's, with its username, wins.
    both = signatures.best_mark(["blacked.com", "onlyfans.com/someone"])
    assert both is not None and both.site == "OnlyFans"


async def test_a_studio_filing_taken_back_tells_whoever_the_studio_is_shared_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Studio a reading made is a Site like any other to a guest: shared with one, its Undo tells
    that guest, as a Site's does."""
    database = await _library(tmp_path)
    try:
        service = _service(database, Receipts())
        await _settle(service, AN_ASSET, ["VIXEN.COM"])
        studio = await database.fetch_one("SELECT id FROM sites WHERE name = 'Vixen'")
        assert studio is not None
        await database.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES ('guest-1', 'orla', 'x', 'guest', 0)",
            (),
        )
        await database.execute(
            "INSERT INTO acl_grants"
            " (id, object_type, object_id, subject_user_id, effect, created_at)"
            " VALUES ('grant-1', 'site', ?, 'guest-1', 'share', 0)",
            (str(studio["id"]),),
        )
        told: list[Audience] = []
        monkeypatch.setattr(service_module, "announce", lambda who, _about: told.append(who))

        assert await service.take_back(username_id=None, site="Vixen", asset_ids=[AN_ASSET])

        assert len(told) == 1 and told[0].users == frozenset({"guest-1"})
        assert await _filed_under(database) == []
    finally:
        await database.close()
