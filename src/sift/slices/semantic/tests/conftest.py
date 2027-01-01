# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.kernel.ml import child as ml_child
from sift.kernel.ml import runtime, session
from sift.slices.semantic import embed
from sift.testing.leaving_the_machine import no_model_arrives


async def settled_ids(database: Database, revision: str) -> set[str]:
    rows = await database.fetch_all(
        "SELECT asset_id FROM semantic_indexed WHERE revision = ?", (revision,)
    )
    return {str(row["asset_id"]) for row in rows}


@pytest.fixture(autouse=True)
def models_in_this_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embed, "ChildRunner", runtime.Runner)
    monkeypatch.setattr(runtime, "loader", session)
    monkeypatch.setattr(ml_child, "DEVICES", ml_child.DeviceQuestion(session.providers))


@pytest.fixture(autouse=True)
def no_download(monkeypatch: pytest.MonkeyPatch) -> None:
    no_model_arrives(monkeypatch)
