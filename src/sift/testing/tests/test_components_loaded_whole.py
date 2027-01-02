# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.db import Connection
from sift.kernel.db_schema import SchemaComponent
from sift.testing import fixtures


async def _nothing(_connection: Connection, _on_disk: int) -> None:
    return None


@pytest.mark.parametrize(
    ("there", "loaded"), [(["leans"], ["sift.main"]), (["leans", "stands"], [])]
)
def test_sift_is_loaded_when_a_neighbor_loaded_half_of_what_a_component_needs(
    monkeypatch: pytest.MonkeyPatch, there: list[str], loaded: list[str]
) -> None:
    on = {"leans": ("stands",), "stands": ()}
    held = {name: SchemaComponent(name, 1, _nothing, on[name], None, False) for name in there}
    asked: list[str] = []
    monkeypatch.setattr(fixtures, "registered_components", lambda: held)
    monkeypatch.setattr("sift.testing.fixtures.importlib.import_module", asked.append)

    fixtures.load_what_a_component_leans_on()

    assert asked == loaded
