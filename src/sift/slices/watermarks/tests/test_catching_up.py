# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel import media
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.slices.watermarks import settings as watermark_settings
from sift.slices.watermarks import weights
from sift.slices.watermarks.service import WatermarkService
from sift.slices.watermarks.store import Store

pytestmark = [pytest.mark.anyio]

READ_ALREADY = "01HX0000000000000000000CU1"
NEVER_READ = "01HX0000000000000000000CU2"
READ_BY_AN_OLDER_MODEL = "01HX0000000000000000000CU3"
REFUSED = "01HX0000000000000000000CU4"
COPY_HAS_GONE = "01HX0000000000000000000CU5"

EVERY_FILE = (READ_ALREADY, NEVER_READ, READ_BY_AN_OLDER_MODEL, REFUSED, COPY_HAS_GONE)


class Preferences:
    def __init__(self, **values: Any) -> None:
        self._values = values

    async def get_app(self, key: str) -> Any:
        return self._values.get(key)


class ModelsOnDisk:
    def __init__(self, *, installed: bool = True, broken: str | None = None) -> None:
        self._installed = installed
        self.broken = broken

    def installed(self) -> bool:
        return self._installed

    def unload(self) -> None:
        return None


async def _library(tmp_path: Path) -> Database:
    database = Database(tmp_path / "catchup.sqlite3", readers=1)
    await database.connect()
    await database.initialize_schema()
    await database.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES ('r1', 'r', '/r', 0)"
    )
    for asset_id in EVERY_FILE:
        await database.execute(
            "INSERT INTO assets (id, identity, media_type, width, height, added_at, probed_at)"
            " VALUES (?, ?, 'image', 1920, 1080, 0, 1)",
            (asset_id, f"identity-{asset_id}"),
        )
        await database.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, rel_path, filename, status, first_seen_at, last_seen_at)"
            " VALUES (?, ?, 'r1', ?, ?, ?, 0, 0)",
            (
                f"loc-{asset_id}",
                asset_id,
                f"{asset_id}.jpg",
                f"{asset_id}.jpg",
                "missing" if asset_id == COPY_HAS_GONE else "present",
            ),
        )
    await database.execute(
        "INSERT INTO watermark_scans (asset_id, revision, identity, found, scanned_at)"
        " VALUES (?, ?, ?, 0, 0)",
        (READ_ALREADY, weights.REVISION, f"identity-{READ_ALREADY}"),
    )
    await database.execute(
        "INSERT INTO watermark_scans (asset_id, revision, identity, found, scanned_at)"
        " VALUES (?, 'an-older-model', ?, 0, 0)",
        (READ_BY_AN_OLDER_MODEL, f"identity-{READ_BY_AN_OLDER_MODEL}"),
    )
    await database.execute(
        "INSERT INTO watermark_refusals (asset_id, created_at) VALUES (?, 0)", (REFUSED,)
    )
    return database


def _service(
    database: Database, *, on: bool = True, read_on_import: bool = True, models: Any = None
) -> WatermarkService:
    return WatermarkService(
        store=Store(database),
        content=cast(Any, None),
        repository=cast(Any, None),
        settings=cast(Any, None),
        hardware=cast(Any, None),
        preferences=Preferences(
            **{
                watermark_settings.ENABLED_KEY: on,
                watermark_settings.DEVICE_KEY: "cpu",
                watermark_settings.READ_ON_IMPORT_KEY: read_on_import,
            }
        ),
        reader=cast(Any, models if models is not None else ModelsOnDisk()),
    )


async def _counted_by_the_term(database: Database, service: WatermarkService) -> int:
    lack = await service.lack()
    assert lack is not None
    counted = await ContentStore(database, cast(Any, None)).count_lacking([lack])
    return counted.files


async def test_nothing_is_lacking_while_the_feature_is_off(tmp_path: Path) -> None:
    database = await _library(tmp_path)
    try:
        service = _service(database, on=False)
        assert await service.lack() is None
        assert await service.unread_among(EVERY_FILE) == set()
    finally:
        await database.close()


async def test_nothing_is_lacking_while_the_models_have_not_been_obtained(tmp_path: Path) -> None:
    database = await _library(tmp_path)
    try:
        service = _service(database, models=ModelsOnDisk(installed=False))
        assert await service.lack() is None
        assert await service.unread_among(EVERY_FILE) == set()
    finally:
        await database.close()


async def test_a_device_that_stopped_answering_leaves_nothing_lacking(tmp_path: Path) -> None:
    database = await _library(tmp_path)
    try:
        service = _service(database, models=ModelsOnDisk(broken="the card stopped answering"))
        assert await service.lack() is None
        assert await service.unread_among(EVERY_FILE) == set()
    finally:
        await database.close()


async def test_a_page_holds_exactly_the_files_a_pass_would_open(tmp_path: Path) -> None:
    database = await _library(tmp_path)
    try:
        service = _service(database)
        assert await service.unread_among(EVERY_FILE) == {NEVER_READ, READ_BY_AN_OLDER_MODEL}
    finally:
        await database.close()


async def test_a_file_whose_bytes_changed_is_read_again(tmp_path: Path) -> None:
    database = await _library(tmp_path)
    try:
        service = _service(database)
        assert READ_ALREADY not in await service.unread_among(EVERY_FILE)
        await database.execute(
            "UPDATE assets SET identity = 'something-else' WHERE id = ?", (READ_ALREADY,)
        )
        assert READ_ALREADY in await service.unread_among(EVERY_FILE)
    finally:
        await database.close()


async def test_an_empty_page_asks_the_database_nothing(tmp_path: Path) -> None:
    database = await _library(tmp_path)
    try:
        assert await _service(database).unread_among([]) == set()
    finally:
        await database.close()


async def test_the_count_and_the_page_agree_about_every_file_that_can_be_opened(
    tmp_path: Path,
) -> None:
    database = await _library(tmp_path)
    try:
        service = _service(database)
        counted = await _counted_by_the_term(database, service)
        paged = await service.unread_among(EVERY_FILE)
        assert paged == {NEVER_READ, READ_BY_AN_OLDER_MODEL}
        assert counted == len(paged)
    finally:
        await database.close()


async def test_settings_count_is_exactly_the_files_the_pass_will_open(tmp_path: Path) -> None:
    from sift.kernel.content import Within
    from sift.slices.watermarks.service import PRODUCT

    database = await _library(tmp_path)
    content = ContentStore(database, cast(Any, None))
    service = _service(database)
    service._content = content

    async def waiting() -> int | None:
        await service.waiting()
        await content._kept.settled()
        return await service.waiting()

    async def refused_by_its_folder() -> Within | None:
        return Within(condition="a.id <> ?", params=(NEVER_READ,))

    try:
        assert await waiting() == 2
        service.follow_folders(refused_by_its_folder)
        assert await waiting() == 1
        await content.record_verdict(READ_BY_AN_OLDER_MODEL, PRODUCT, code="no_frame", reason="x")
        assert await waiting() == 0
    finally:
        await database.close()


async def test_raising_the_matcher_reads_the_marked_files_again_and_the_figure_falls_to_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from sift.slices.watermarks import frames, signatures

    database = await _library(tmp_path)
    await database.execute(
        "INSERT INTO watermark_reads (asset_id, text, site, confidence, revision, matcher_version,"
        " read_at) VALUES (?, 'x', '', 0.5, ?, ?, 0)",
        (READ_ALREADY, weights.REVISION, signatures.MATCHER_VERSION),
    )

    class ReadsNothing(ModelsOnDisk):
        async def read_frame(self, _stacked: object) -> list[object]:
            return []

    content = ContentStore(database, cast(Any, None))
    service = _service(database, models=ReadsNothing())
    service._content = content

    async def resolve(_content: object, asset_id: str, **_: object) -> object:
        asset = SimpleNamespace(
            width=1920,
            height=1080,
            probed_at=1,
            identity=f"identity-{asset_id}",
            media_type="image",
            duration_ms=0,
        )
        return SimpleNamespace(asset=asset, path=tmp_path / f"{asset_id}.jpg")

    async def one_frame(*_: object, **__: object) -> object:
        return object()

    monkeypatch.setattr(media, "resolve_decodable", resolve)
    monkeypatch.setattr(frames, "read", one_frame)

    async def waiting() -> int | None:
        await service.waiting()
        await content._kept.settled()
        return await service.waiting()

    try:
        assert await waiting() == 2
        assert await service.unread_among(EVERY_FILE) == {NEVER_READ, READ_BY_AN_OLDER_MODEL}
        monkeypatch.setattr(signatures, "MATCHER_VERSION", signatures.MATCHER_VERSION + 1)
        assert await waiting() == 3
        page = await service.unread_among(EVERY_FILE)
        assert page == {NEVER_READ, READ_BY_AN_OLDER_MODEL, READ_ALREADY}
        for asset_id in sorted(page):
            await service.read_asset(asset_id)
        assert await service.unread_among(EVERY_FILE) == set()
        assert await waiting() == 0
    finally:
        await database.close()


async def test_a_file_read_with_no_picture_in_it_is_given_up_on_and_leaves_the_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from sift.slices.watermarks import service as marks

    written: list[tuple[str, str, str, bool]] = []

    class Content:
        async def record_verdict(
            self, asset_id: str, product: str, *, code: str, reason: str, transient: bool = False
        ) -> None:
            written.append((asset_id, str(product), code, transient))

    database = await _library(tmp_path)
    service = _service(database)
    service._content = cast(Any, Content())
    probed: dict[str, int | None] = {NEVER_READ: 1, READ_BY_AN_OLDER_MODEL: None}

    async def resolve(_content: object, asset_id: str, **_: object) -> object:
        asset = SimpleNamespace(width=0, height=0, probed_at=probed[asset_id])
        return SimpleNamespace(asset=asset, path=tmp_path / f"{asset_id}.webp")

    monkeypatch.setattr(media, "resolve_decodable", resolve)
    try:
        assert await service.read_asset(NEVER_READ) is None
        assert await service.read_asset(READ_BY_AN_OLDER_MODEL) is None
    finally:
        await database.close()

    assert written == [(NEVER_READ, marks.PRODUCT, "no_picture", False)]
