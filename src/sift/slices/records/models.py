# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pydantic import Field

from sift.kernel.wire import Wire


class FieldDescription(Wire):
    """One field, as a screen renders it."""

    key: str
    subject: str
    label: str
    kind: str
    shown: str
    group: str = "record"
    editable: bool
    imported: bool = False
    help: str | None = None
    suggests: str | None = None
    links_to: str | None = None
    entry: str | None = None
    ordered: bool = False


class FieldRegistry(Wire):
    """Every described field, grouped by what it belongs to, each group in reading order."""

    subjects: dict[str, list[FieldDescription]] = Field(default={})
