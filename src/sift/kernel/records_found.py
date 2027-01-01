# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass

from sift.kernel.records_registry import Subject


@dataclass(frozen=True, slots=True)
class SourceAnswer:
    source_id: str
    source_name: str
    records: list[FoundRecord]
    fetched_at: int
    fresh: bool
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class SourceLink:
    source_id: str
    source_name: str
    remote_id: str
    record: FoundRecord
    fetched_at: int


@dataclass(frozen=True, slots=True)
class FoundRecord:
    source_id: str
    remote_id: str
    subject: Subject
    name: str
    disambiguation: str | None = None
    image_url: str | None = None
    pictures: tuple[str, ...] = ()
    file_count: int | None = None
    fields: Mapping[str, object] = dataclasses.field(default_factory=dict)
    confidence: float = 0.0
    every_word: bool = True
    extra: Mapping[str, object] = dataclasses.field(default_factory=dict)
    refs: Mapping[str, Mapping[str, str]] = dataclasses.field(default_factory=dict)

    def id_for(self, kind: str, name: str) -> str | None:
        wanted = name.strip().casefold()
        for named, remote_id in (self.refs.get(kind) or {}).items():
            if named.strip().casefold() == wanted and remote_id:
                return remote_id
        return None
