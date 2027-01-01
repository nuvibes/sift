# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from sift.slices.insights import metrics, rollup, store
from sift.slices.insights.metrics import METRICS
from sift.slices.insights.store import DayRow, count_day
from sift.slices.insights.tests.conftest import DAY, World, at

pytestmark = pytest.mark.integration

MINUTE = 60_000
PREV = DAY - timedelta(days=1)
LONG_AGO = DAY - timedelta(days=200)

NAMES = ("V0", "P", "V1", "R", "V2", "F1", "F2", "F3", "D")


async def _the_day(world: World) -> dict[str, str]:
    files = {
        "V0": await world.add_file("video", length_ms=60 * MINUTE),
        "P": await world.add_file("image", length_ms=None),
        "V1": await world.add_file("video", length_ms=10 * MINUTE),
        "R": await world.add_file("video", length_ms=10 * MINUTE),
        "V2": await world.add_file("video", length_ms=2 * MINUTE),
        "F1": await world.add_file("video", length_ms=120 * MINUTE),
        "F2": await world.add_file("video", length_ms=120 * MINUTE),
        "F3": await world.add_file("video", length_ms=120 * MINUTE),
        "D": await world.add_file("video"),
    }
    f = files
    await world.sit(f["V0"], at(23, 50, PREV), 30 * MINUTE)
    await world.sit(f["P"], at(8), 600 * MINUTE, screen="panel")
    for minute in (0, 10, 20):
        await world.sit(f["V1"], at(9, minute), 5 * MINUTE, screen="panel")
    await world.sit(f["R"], at(12, 0, LONG_AGO), 2 * MINUTE, screen="panel")
    await world.sit(f["R"], at(12), 1 * MINUTE, screen="panel")
    await world.wall("evening", at(20), at(21), arrangement="wall-one")
    for name, minute, length in (
        ("F1", 0, 40 * MINUTE),
        ("F2", 20, 40 * MINUTE),
        ("F3", 30, 10_000),
    ):
        await world.sit(
            f[name], at(20, minute), length, screen="theater", theater_session="evening"
        )
    await world.wall("idle", at(21, 10), at(23))
    await world.sit(f["V2"], at(22), 120 * MINUTE, screen="corner")

    await world.person_on(f["V1"], "p-1")
    await world.run("INSERT INTO asset_people (asset_id, person_id) VALUES (?, 'p-1')", (f["R"],))
    await world.run("INSERT INTO sites (id, name, created_at) VALUES ('s-1', 'Another Studio', 1)")
    await world.run(
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES ('u-1', 's-1', 'handle', 1)"
    )
    await world.run(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, 'u-1')", (f["V1"],)
    )
    await world.run("INSERT INTO tags (id, name, created_at) VALUES ('t-1', 'runway', 1)")
    await world.run("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, 't-1')", (f["R"],))
    await world.run("INSERT INTO collections (id, name, created_at) VALUES ('c-1', 'evening', 1)")
    await world.run(
        "INSERT INTO collection_items (collection_id, asset_id) VALUES ('c-1', ?)", (f["V2"],)
    )
    await world.run("INSERT INTO photo_sets (id, name, created_at) VALUES ('ps-1', 'shoot', 1)")
    await world.run(
        "INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES ('ps-1', ?)", (f["V1"],)
    )
    await world.run(
        "INSERT INTO songs (id, name, name_sort, created_at) VALUES ('so-1', 'tune', 'tune', 1)"
    )
    await world.run(
        "INSERT INTO song_files (asset_id, song_id, added_at) VALUES (?, 'so-1', 1)", (f["P"],)
    )
    await world.run("UPDATE assets SET size_bytes = 1000 WHERE id = ?", (f["V1"],))
    for asset_id in files.values():
        await world.set_hidden(asset_id, False)

    for kind, before, after in (("rating", None, 4), ("favorite", 0, 1), ("o", 0, 1)):
        await world.run(
            "INSERT INTO opinions (id, user_id, subject_kind, subject_id, kind, before, after, at)"
            " VALUES (?, ?, 'asset', ?, ?, ?, ?, ?)",
            (world._id("o"), world.user, f["V1"], kind, before, after, at(10)),
        )
    for queue, verb, payload in (
        ("identified", "decided", {"act": "named-groups", "track_ids": ["a", "b"]}),
        ("ledger", "filed", {}),
    ):
        decision = world._id("d")
        await world.run(
            "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload,"
            " decided_at, verb, actor_kind, actor_id) VALUES (?, ?, ?, 't', '', ?, ?, ?, 'user', ?)",
            (decision, queue, world.user, json.dumps(payload), at(15), verb, world.user),
        )
        if verb == "filed":
            await world.run(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                " VALUES (?, 'asset', ?)",
                (decision, f["V1"]),
            )
    await world.run(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, worker_ms, files)"
        " VALUES ('r-1', 'fingerprint', ?, ?, ?, 60000, ?)",
        (at(3), at(3), at(4), json.dumps({"video": {"n": 4}})),
    )
    await world.run(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " created_at) VALUES ('ft-1', ?, 0, 1, 1, 1.0, ?)",
        (f["P"], at(3) * 1000),
    )

    await world.run(
        "INSERT INTO app_sessions (id, user_id, client_kind, started_at_ms, last_at_ms)"
        " VALUES ('as-1', ?, 'computer', ?, ?)",
        (world.user, at(7, 55) * 1000, at(9, 30) * 1000),
    )
    for n, hidden in enumerate((0, 0, 1)):
        await world.run(
            "INSERT INTO page_visits (id, user_id, app_session_id, place, hidden, opened_at_ms,"
            " last_at_ms, front_ms, client_kind) VALUES (?, ?, 'as-1', 'person', ?, ?, ?, 1, 'computer')",
            (f"pv-{n}", world.user, hidden, at(8, n) * 1000, at(8, n) * 1000),
        )
    for name, place in (("V1", "library"), ("P", "favorites")):
        await world.run("UPDATE plays SET opened_from = ? WHERE asset_id = ?", (place, f[name]))
    await world.run(
        "INSERT INTO downloads (id, url, url_hash, state, created_at, finished_at, asset_id,"
        " requested_by) VALUES ('dl-1', 'https://example.invalid/a', 'h', 'done', ?, ?, ?, ?)",
        (at(9), at(10), f["V1"], world.user),
    )
    await world.run("DELETE FROM assets WHERE id = ?", (f["D"],))
    await world.run("UPDATE file_departures SET ended_at = ? WHERE asset_id = ?", (at(13), f["D"]))
    return files


def _expected(f: dict[str, str]) -> dict[str, dict[str, tuple[int, int]]]:
    m = MINUTE
    return {
        "viewed_ms": {"": (126 * m, 0)},
        "viewed_ms:kind": {"video": (51 * m, 0), "image": (15 * m, 0), "theater": (60 * m, 0)},
        "sittings": {"": (7, 0)},
        "sittings:kind": {"image": (1, 0), "video": (5, 0), "theater": (1, 0)},
        "files_viewed": {"": (4, 0)},
        "files_viewed:kind": {"image": (1, 0), "video": (3, 0)},
        "theater_files": {"wall-one": (2, 0)},
        "viewed_ms:person": {"p-1": (16 * m, 0)},
        "files_viewed:person": {"p-1": (2, 0)},
        "viewed_ms:site": {"s-1": (15 * m, 0)},
        "viewed_ms:tag": {"t-1": (1 * m, 0)},
        "viewed_ms:collection": {"c-1": (15 * m, 0)},
        "viewed_ms:photo_set": {"ps-1": (15 * m, 0)},
        "photo_sets_viewed": {"": (1, 0)},
        "viewed_ms:song": {"so-1": (15 * m, 0)},
        "sittings:file": {
            f"image:{f['P']}": (1, 0),
            f"video:{f['V1']}": (3, 0),
            f"video:{f['R']}": (1, 0),
            f"video:{f['V2']}": (1, 0),
        },
        "viewed_ms:hour": {
            "00": (20 * m, 0),
            "08": (15 * m, 0),
            "09": (15 * m, 0),
            "12": (1 * m, 0),
            "20": (60 * m, 0),
            "22": (15 * m, 0),
        },
        "viewed_ms:weekday": {"2": (126 * m, 0)},
        "theater_ms:wall": {"wall-one": (60 * m, 0)},
        "pickups": {"": (5, 0)},
        "first_opened:person": {"p-1": (2, 0)},
        "first_opened:kind": {"image": (1, 0), "video": (3, 0)},
        "earliest_start": {"": (8 * 60, 0)},
        "latest_finish": {"": (22 * 60 + 15, 0)},
        "rated": {"": (1, 0)},
        "rated:file": {f["V1"]: (1, 0)},
        "starred": {"": (1, 0)},
        "starred:file": {f["V1"]: (1, 0)},
        "o": {"": (1, 0)},
        "o:file": {f["V1"]: (1, 0)},
        "decided": {"": (1, 0)},
        "decided:queue": {"identified": (1, 0)},
        "faces_named": {"": (2, 0)},
        "files_filed": {"": (1, 0)},
        "files_added": {"": (9, 0)},
        "files_added:site": {"s-1": (1, 0)},
        "files_removed": {"": (1, 0)},
        "work_ms:family": {"fingerprint": (60_000, 0)},
        "faces_found": {"": (1, 0)},
        "fingerprints_made": {"": (4, 0)},
        "first_file": {f["P"]: (at(8), 0)},
        "last_file": {f["V2"]: (at(22, 15), 0)},
        "new_favourites:file": {f["V1"]: (3, 0)},
        "rediscovered:file": {f["R"]: ((at(12) - at(12, 0, LONG_AGO)) // 86400, 0)},
        "session_ms:session": {"as-1": (3, 0)},
        "session_pages:session": {"as-1": (3, 1)},
        "sittings:opened_from": {"library": (3, 0), "favorites": (1, 0)},
        "session_ms:device": {"computer": (3, 0)},
        "front_ms:screen": {"person": (3, 1)},
        "downloads": {"": (1, 0)},
        "download_bytes": {"": (1000, 0)},
    }


def _by(rows: list[DayRow], metric: str) -> dict[str, tuple[int, int]]:
    return {row.key: (row.whole, row.hidden) for row in rows if row.metric == metric}


async def test_every_metric_is_its_hand_count(world: World) -> None:
    files = await _the_day(world)
    expected = _expected(files)
    assert set(expected) == set(METRICS), "a metric with no hand count"
    counted = await count_day(world.db.fetch_all, world.user, DAY)
    wrong = {
        metric: (_by(counted, metric), want)
        for metric, want in expected.items()
        if _by(counted, metric) != want
    }
    assert wrong == {}
    assert expected["rediscovered:file"][files["R"]][0] >= metrics.REDISCOVERED_AFTER_DAYS


async def test_a_username_filed_after_the_cut_adds_the_day_up_again(world: World) -> None:
    files = await _the_day(world)
    stamp = await store.stamp_of(world.db, world.user)
    async with world.db.write() as connection:
        await store.write_day(
            connection,
            world.user,
            DAY,
            await count_day(world.db.fetch_all, world.user, DAY),
            stamp,
        )
    await world.run(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, 'u-1')", (files["V2"],)
    )
    await world.set_hidden(files["V2"], False)
    (progress,) = await world.db.fetch_all(
        "SELECT dirty_from FROM insight_progress WHERE user_id = ?", (world.user,)
    )
    assert progress["dirty_from"] == DAY.isoformat()
    assert await rollup.add_up_again(world.db)
    stored = await store.rows(
        world.db,
        world.user,
        DAY,
        DAY,
        ["viewed_ms:site", "files_added:site"],
        now=at(12) + 30 * 86400,
    )
    assert _by(list(stored.rows), "viewed_ms:site") == {"s-1": (30 * MINUTE, 0)}
    assert _by(list(stored.rows), "files_added:site") == {"s-1": (2, 0)}
    assert not await rollup.add_up_again(world.db)
