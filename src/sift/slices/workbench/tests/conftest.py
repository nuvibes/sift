# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.workbench import ASSET, Band, Preview, Reversal, Summary, Workbench
from sift.slices.workbench.service import WorkbenchService
from sift.slices.workbench.store import Store
from sift.testing.fixtures import create_user


@dataclass
class FakeQueue:
    name: str = "things"
    title: str = "Things waiting"
    decision: str = "Say yes or no to a thing."
    verb: str = "things to answer"
    verb_one: str = "thing to answer"
    icon: str = "inbox"
    count: int = 0
    band: Band = Band.DECISION
    group: str | None = None
    group_title: str | None = None
    purpose: str | None = "Things somebody has to answer."
    preview: tuple[Preview, ...] = ()
    pictured_from: list[str] = field(default_factory=list)
    present: bool = True
    reverses: bool = True
    final: bool = False
    reversed_with: list[tuple[str, str]] = field(default_factory=list)
    fails: Exception | None = None
    counts: Reversal | None = None
    picture_fault: Exception | None = None

    @property
    def reversible(self) -> bool:
        return not self.final

    async def available(self) -> bool:
        return self.present

    async def survey(self, viewer: Viewer) -> Summary:
        return Summary(
            name=self.name,
            title=self.title,
            decision=self.decision,
            verb=self.verb,
            verb_one=self.verb_one,
            icon=self.icon,
            count=self.count,
            preview=self.preview,
        )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        self.pictured_from.append(payload)
        if self.picture_fault is not None:
            raise self.picture_fault
        return tuple(Preview(kind=ASSET, id=one) for one in json.loads(payload).get("shows", ()))

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        if self.fails is not None:
            raise self.fails
        self.reversed_with.append((receipt_id, payload))
        return self.counts if self.counts is not None else self.reverses


@pytest.fixture
async def store(temp_db: Database) -> Store:
    await temp_db.initialize_schema()
    return Store(temp_db)


@pytest.fixture
def workbench() -> Workbench:
    return Workbench()


@pytest.fixture
def service(store: Store, workbench: Workbench) -> WorkbenchService:
    return WorkbenchService(store=store, workbench=workbench)


@pytest.fixture
async def admin(temp_db: Database, store: Store) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)
