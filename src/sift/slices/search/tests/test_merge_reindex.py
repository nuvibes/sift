# SPDX-License-Identifier: AGPL-3.0-or-later
"""A merge of people or of Sites reindexes the files whose text it changed, and only those.

Each test presses the merge, runs the jobs it queued and nothing else, then holds every file's row
to a fresh whole build: a file the merge changed and did not name would differ there.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import wiring
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.ids import new_id
from sift.slices.people.service import PeopleService
from sift.slices.search.tests.conftest import (
    World,
    db_path,
    found,
    read,
    reindex,
    sign_in,
    write,
)

pytestmark = [pytest.mark.integration]

_ROWS = (
    "SELECT asset_id, title, filename, path, tags, people, usernames, collections, sites, music"
    " FROM assets_fts ORDER BY asset_id"
)
_PERSON = "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)"
_ALIAS = "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)"
_ON_FILE = "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)"
_SITE = "INSERT INTO sites (id, name, kind) VALUES (?, ?, 'video')"
_SITE_ALIAS = "INSERT INTO site_aliases (id, site_id, alias) VALUES (?, ?, ?)"
_USERNAME = "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)"
_FILED = "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"
_ASSET = (
    "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at)"
    " VALUES (?, ?, 'video', 1024, ?, 0)"
)


def _index(client: TestClient) -> list[dict[str, object]]:
    return read(db_path(client), _ROWS)


def _whole_library_jobs(client: TestClient) -> list[dict[str, object]]:
    rows = read(
        db_path(client),
        "SELECT payload FROM jobs WHERE type = 'fts_reindex' AND state = 'queued'",
    )
    return [one for one in rows if json.loads(str(one["payload"])).get("scope") != "catch_up"]


def _run_named(client: TestClient) -> list[str]:
    """Run every queued named reindex, as its job would, and say which files it named."""
    named: list[str] = []
    for row in read(
        db_path(client),
        "SELECT id, payload FROM jobs WHERE type = 'fts_reindex_files' AND state = 'queued'",
    ):
        ids = [str(one) for one in json.loads(str(row["payload"]))["asset_ids"]]
        reindex(db_path(client), asset_ids=ids)
        write(db_path(client), [("DELETE FROM jobs WHERE id = ?", (row["id"],))])
        named.extend(ids)
    return named


def _equals_a_fresh_build(client: TestClient) -> list[dict[str, object]]:
    left = _index(client)
    reindex(db_path(client))
    assert left == _index(client), "a file the merge changed was not reindexed"
    return left


def test_a_people_merge_reindexes_exactly_the_files_whose_names_changed(
    client: TestClient, world: World
) -> None:
    """The person going is on the beach clip, which the survivor is on too, and alone on the
    private one; the survivor alone is on the walk. The vaulted file carries somebody unrelated
    and must not be named."""
    sign_in(client)
    keeper, other = new_id(), new_id()
    write(
        db_path(client),
        [
            (_PERSON, (keeper, "Odile Fenwick")),
            (_ALIAS, (new_id(), keeper, "Odie")),
            (_PERSON, (other, "Wren Ashdown")),
            (_ON_FILE, (world.beach, keeper)),
            (_ON_FILE, (world.walk, keeper)),
            (_ON_FILE, (world.private, world.person)),
            (_ON_FILE, (world.vaulted, other)),
        ],
    )
    reindex(db_path(client))

    merged = client.post("/api/people/merge", json={"into": keeper, "people": [world.person]})
    assert merged.status_code == 200, merged.text

    assert not _whole_library_jobs(client), "the merge queued a whole-library rebuild"
    assert sorted(_run_named(client)) == sorted([world.beach, world.walk, world.private])
    rows = {str(row["asset_id"]): row for row in _equals_a_fresh_build(client)}
    assert "Jane Doe" in str(rows[world.walk]["people"])
    assert "Odile Fenwick" in str(rows[world.private]["people"])
    assert sorted(found(client, q="Odie")[0]) == sorted([world.beach, world.walk, world.private])


def test_a_site_merge_reindexes_exactly_the_files_whose_site_text_changed(
    client: TestClient, world: World
) -> None:
    """TikTok goes into ShortClips. Its `janed` has a twin there, so the twin's own file gains the
    going username's display name; the beach clip is under both Sites; `solo` moves without a twin.
    The vaulted file is under a third Site and must not be named."""
    sign_in(client)
    keeper, far = new_id(), new_id()
    twin, other, solo, elsewhere = new_id(), new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (_SITE, (keeper, "ShortClips")),
            (_SITE_ALIAS, (new_id(), keeper, "SC")),
            (_SITE, (far, "Faraway")),
            (_USERNAME, (twin, keeper, "janed")),
            (_USERNAME, (other, keeper, "otherone")),
            (_USERNAME, (solo, world.site, "solo")),
            (_USERNAME, (elsewhere, far, "farname")),
            ("UPDATE usernames SET display_name = 'Jane Roe' WHERE id = ?", (world.username,)),
            (_FILED, (world.beach, other)),
            (_FILED, (world.walk, twin)),
            (_FILED, (world.private, solo)),
            (_FILED, (world.vaulted, elsewhere)),
        ],
    )
    reindex(db_path(client))

    merged = client.post("/api/sites/merge", json={"into": keeper, "sites": [world.site]})
    assert merged.status_code == 200, merged.text

    assert not _whole_library_jobs(client), "the merge queued a whole-library rebuild"
    assert sorted(_run_named(client)) == sorted([world.beach, world.walk, world.private])
    rows = {str(row["asset_id"]): row for row in _equals_a_fresh_build(client)}
    assert "TikTok" in str(rows[world.walk]["sites"])
    assert "Jane Roe" in str(rows[world.walk]["usernames"])
    assert "ShortClips" in str(rows[world.private]["sites"])
    assert "TikTok" not in str(rows[world.vaulted]["sites"])


def _read_steps(path: Path, client: TestClient, *, person: str, site: str) -> int:
    """The steps the two merges' own reads of their file sets take, on a counting connection."""

    async def run() -> int:
        heard: list[StatementRun] = []
        statement_budget().heard = heard
        counted = Database(path, readers=1)
        try:
            await counted.connect()
            access = wiring.part_of_app(cast(FastAPI, client.app), wiring.ACCESS)
            service = PeopleService(counted, access)
            await service.assets_of_person(person)
            await service.assets_of_site(site)
        finally:
            statement_budget().heard = None
            await counted.close()
        reads = [
            run
            for run in heard
            if "SELECT DISTINCT au.asset_id" in run.sql
            or ("FROM asset_people WHERE person_id" in run.sql)
        ]
        assert len(reads) == 2, [run.sql for run in heard]
        return sum(run.steps for run in reads)

    return asyncio.run(run())


def test_the_merges_read_of_their_files_costs_the_same_in_a_larger_library(
    client: TestClient, world: World
) -> None:
    """Four hundred files more, each on a person and a username of their own, add nothing to what
    the merges read to name their files: the reads go by key, sized by the merge."""
    path = db_path(client)
    at_small = _read_steps(path, client, person=world.person, site=world.site)

    far = new_id()
    statements: list[tuple[str, tuple[object, ...]]] = [(_SITE, (far, "Faraway"))]
    for number in range(400):
        asset, person, username = new_id(), new_id(), new_id()
        statements += [
            (_ASSET, (asset, f"digest-more-{number}", f"VID_{number}.mp4")),
            (_PERSON, (person, f"Extra {number}")),
            (_ON_FILE, (asset, person)),
            (_USERNAME, (username, far, f"extra{number}")),
            (_FILED, (asset, username)),
        ]
    write(path, statements)
    write(path, [("ANALYZE", ())])
    at_large = _read_steps(path, client, person=world.person, site=world.site)

    assert at_small > 0
    assert at_large <= at_small + 64, f"{at_small} steps grew to {at_large} with the library"
