# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two lines about a held writer are diagnostics, written at Detailed; and a file deleted
before its decode is said as gone, with no security event."""

from __future__ import annotations

import json
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import db as db_module
from sift.kernel import db_writer, ingress
from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.ingress import (
    TRANSIENT_REASONS,
    IngressRejected,
    IngressResult,
    Origin,
    Reason,
    verify_decodable,
    verify_ingress,
    verify_probed,
)
from sift.kernel.log import apply_log_preferences, configure_logging, hold_detailed
from sift.kernel.webp import WebpError
from sift.testing.eventually import until

_FIXTURES = Path(ingress.__file__).parent / "tests" / "fixtures" / "ingress"
_PER_FILE = 1024 * 1024


def _said(capsys: pytest.CaptureFixture[str]) -> list[tuple[str, str]]:
    lines = [json.loads(one) for one in capsys.readouterr().out.splitlines() if one.startswith("{")]
    return [(line["event"], line["level"]) for line in lines]


async def _held(folder: Path) -> None:
    """One write block that goes over both limits while it holds the writer."""
    database = Database(folder / "held.sqlite3")
    await database.connect()
    said = 0
    real = db_writer._writer_still_held

    def counted(*args: Any) -> None:
        nonlocal said
        said += 1
        real(*args)

    try:
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(db_module, "WRITER_HELD_SECONDS", 0.01)
            patched.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
            patched.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
            patched.setattr(db_module, "_writer_still_held", counted)
            async with database.write() as connection:
                await connection.execute("CREATE TABLE IF NOT EXISTS held (n INTEGER)")
                await until(lambda: said > 0, "the held line")
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_held_writer_is_said_at_detailed_and_not_at_normal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    apply_log_preferences(detailed=False, per_file_bytes=_PER_FILE)
    await _held(tmp_path)
    assert not {"db.write_held", "db.writer_held"} & {event for event, _ in _said(capsys)}

    try:
        apply_log_preferences(detailed=True, per_file_bytes=_PER_FILE)
        await _held(tmp_path)
        assert {("db.write_held", "debug"), ("db.writer_held", "debug")} <= set(_said(capsys))
    finally:
        apply_log_preferences(detailed=False, per_file_bytes=_PER_FILE)


@pytest.mark.integration
async def test_a_recording_has_the_held_lines_whatever_the_setting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    hold_detailed(True)
    try:
        await _held(tmp_path)
    finally:
        hold_detailed(False)
    assert {"db.write_held", "db.writer_held"} <= {event for event, _ in _said(capsys)}


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


def _taken_in(tmp_path: Path, name: str = "accepted.jpg") -> IngressResult:
    copy = tmp_path / name
    shutil.copyfile(_FIXTURES / name, copy)
    return verify_ingress(copy, origin=Origin.SCAN, settings=_settings(tmp_path))


async def _probed(result: IngressResult, *, settings: Settings) -> None:
    argv = [settings.ffprobe_path, "-v", "error", "-of", "json", str(result.path)]
    await verify_probed(result, argv, settings=settings)


@pytest.mark.integration
@pytest.mark.parametrize("asked", [verify_decodable, _probed])
async def test_a_file_deleted_between_the_gate_and_the_decoder_is_said_as_gone(
    asked: Callable[..., Awaitable[None]], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    result = _taken_in(tmp_path)
    result.path.unlink()

    with pytest.raises(IngressRejected) as refused:
        await asked(result, settings=_settings(tmp_path))

    assert refused.value.reason in TRANSIENT_REASONS
    said = _said(capsys)
    assert ("ingress.file_gone", "info") in said
    assert "security.ingress_rejected" not in {event for event, _ in said}


@pytest.mark.integration
async def test_an_animated_webp_deleted_before_its_reader_is_said_as_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sift.kernel import webp

    async def unread(*_args: object, **_kwargs: object) -> None:
        raise WebpError("no such file")

    configure_logging("INFO")
    monkeypatch.setattr(webp, "inspect", unread)
    media = next(one for one in ingress.ALLOWED_MEDIA if one.name == "webp-animated")
    gone = IngressResult(path=tmp_path / "gone.webp", media=media, size=1, origin=Origin.SCAN)

    with pytest.raises(IngressRejected) as refused:
        await verify_decodable(gone, settings=_settings(tmp_path))

    assert refused.value.reason is Reason.UNREADABLE
    assert ("ingress.file_gone", "info") in _said(capsys)


@pytest.mark.integration
async def test_a_file_the_decoder_refuses_and_that_cannot_be_looked_at_is_still_a_security_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    result = _taken_in(tmp_path)
    settings = _settings(tmp_path)
    real_stat = Path.stat

    def refused_stat(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == result.path:
            raise PermissionError("in use")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", refused_stat)
    refusal = await ingress._reject_decoded(
        Reason.NOT_DECODABLE, result, settings, "handle", "moov atom not found"
    )

    assert refusal.reason is Reason.NOT_DECODABLE
    assert ("security.ingress_rejected", "warning") in _said(capsys)
