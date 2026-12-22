# SPDX-License-Identifier: AGPL-3.0-or-later
"""Kept recordings stay few, and the copy that leaves carries no name, place or secret."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from sift.slices.diagnosis import kept
from sift.slices.diagnosis.models import BrowserHalf
from sift.slices.diagnosis.router import OTHER_ROUTE, by_template
from sift.slices.diagnosis.tests.scene import Scene, cid

#: One of each thing a recording must never carry, planted wherever a value could be text. The
#: e-mail and the token are put together here, so no line of this file reads as a leak.
PLANTED = (
    "holiday-at-the-lake.mp4",
    "//nas/first/Videos",
    "C:/disk/Videos/holiday-at-the-lake.mp4",
    "Bryn Calloway",
    "A Summer Afternoon",
    "nas-first.example",
    "bryn.calloway" + "@" + "example.com",
    "tok_" + "9f8e7d6c5b4a3928" * 2,
    "sessionid=" + "3c2b1a0f" * 3,
)


def planted_scene() -> Scene:
    scene = Scene()
    words = " ".join(PLANTED)
    for at, value in enumerate(PLANTED):
        # Every field of every line the window reads, given a planted value instead of its own.
        scene.line(
            at,
            {
                "event": "http.request",
                "route": value,
                "status": 200,
                "duration_ms": 1500.0,
                "correlation_id": cid(at),
                "detail": words,
                "path": value,
            },
        )
        scene.line(
            at,
            {
                "event": "timing",
                "stage": value,
                "statement": value,
                "duration_ms": 900.0,
                "correlation_id": value,
                "sql": words,
            },
            logging.DEBUG,
        )
        scene.line(
            at,
            {
                "event": "timing",
                "stage": "db.read",
                "statement": f"select:assets#1f3c9a2b WHERE title = '{value}'",
                "duration_ms": 900.0,
                "correlation_id": cid(at),
            },
            logging.DEBUG,
        )
        for event in ("lanes.waited", "db.writer_held", "loop.held"):
            scene.event(
                at,
                event,
                storage=value,
                seconds=value,
                job_type=value,
                at=words,
                correlation_id=value,
                statement=value,
            )
    scene.write_block(0.0, 400.0, 500.0, task="holiday-at-the-lake.mp4")
    scene.sample(
        100.0,
        storages={"s1": {"remote": True, "active": 1, "waiting": 0, "achieved_mb_per_second": 1.0}},
    )
    browser = BrowserHalf.model_validate(
        {
            "requests": [
                {
                    "correlation_id": None,
                    "route": f"/api/assets/{value}?q={value}",
                    "started_ms": 1.0,
                    "queued_ms": 0.0,
                    "waiting_ms": 1.0,
                    "download_ms": 1.0,
                    "total_ms": 3.0,
                }
                for value in PLANTED
            ]
        }
    )
    scene.browser = by_template(browser, {"/api/assets"})
    return scene


def test_the_export_carries_none_of_what_was_planted() -> None:
    out = kept.exported(planted_scene().document())
    for value in PLANTED:
        assert value not in out, value
    for fragment in ("Calloway", "holiday", "Summer", "example", "//nas", "C:/disk", "tok_"):
        assert fragment not in out, fragment
    shown = json.loads(out)
    assert {one["route"] for one in shown["requests"] if one["browser_ms"]} == {OTHER_ROUTE}


def test_the_export_hides_names_whatever_the_logs_own_setting(monkeypatch: object) -> None:
    scene = Scene()
    scene.request(1, at_ms=0.0, server_ms=1500.0, route="/api/assets/{asset_id}")
    document = scene.document()
    # A route template that somehow named a home folder is still reduced on the way out.
    document["server"]["requests"][cid(1)]["route"] = "/" + "home/Bryn Calloway/clip"
    assert "Calloway" not in kept.exported(document)


def test_kept_recordings_are_bounded_by_count_and_age(tmp_path: Path) -> None:
    now = time.time()
    for n in range(kept.KEEP_MOST + 3):
        scene = Scene()
        document = scene.document()
        document["id"] = cid(n)
        kept.save(tmp_path, document, now=now)
    names = sorted(one.stem for one in kept.folder_of(tmp_path).glob("*.json"))
    assert len(names) == kept.KEEP_MOST and names[0] == cid(3)
    oldest = kept.folder_of(tmp_path) / f"{cid(3)}.json"
    os.utime(oldest, (now - kept.KEEP_SECONDS - 10, now - kept.KEEP_SECONDS - 10))
    kept.trim(kept.folder_of(tmp_path), now=now)
    assert not oldest.exists()
    listed = kept.listed(tmp_path)
    assert listed[0]["id"] == cid(kept.KEEP_MOST + 2)
    assert listed[0]["headline"] == "Nothing was slower than Sift's own limits."
    assert kept.load(tmp_path, cid(5)) is not None and kept.load(tmp_path, cid(1)) is None
