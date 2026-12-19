# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an admin wrote reaches an admin only: a Details text and the admins-only keys of a record
go out to anybody else as nothing, and outside a request nobody is an admin."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

import sift.kernel.records  # noqa: F401  (declares the shipped fields)
from sift.kernel.records_registry import admins_only_keys
from sift.kernel.wire import AdminNote, ReaderRecord, Wire, admin_reads, reading_as_admin

pytestmark = pytest.mark.unit


class Thing(Wire):
    details: AdminNote = None
    record: ReaderRecord = None


@pytest.fixture(autouse=True)
def _nobody() -> Iterator[None]:
    yield
    reading_as_admin(False)


def _sent(**fields: Any) -> dict[str, Any]:
    return Thing(**fields).model_dump(mode="json")


def test_outside_a_request_nobody_reads_as_an_admin() -> None:
    assert admin_reads() is False
    assert _sent(details="kept back")["details"] is None


def test_a_details_text_goes_to_an_admin_and_as_null_to_anybody_else() -> None:
    reading_as_admin(True)
    assert admin_reads() is True
    assert _sent(details="seen")["details"] == "seen"
    reading_as_admin(False)
    assert _sent(details="seen")["details"] is None


def test_a_record_loses_its_admins_only_keys_for_anybody_but_an_admin() -> None:
    kept_back = admins_only_keys()
    assert "details" in kept_back
    assert "aliases" not in kept_back
    record = {"details": "an admin wrote this", "aliases": ["Wren"]}

    assert _sent(record=record)["record"] == {"aliases": ["Wren"]}
    assert _sent(record=None)["record"] is None
    reading_as_admin(True)
    assert _sent(record=record)["record"] == record
