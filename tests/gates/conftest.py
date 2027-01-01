# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the gate tests share."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.gates.client_copy import ClientCopy, copied


@pytest.fixture(scope="session")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ClientCopy]:
    """This worker's own copy of the browser client, to plant a fault in."""
    with copied(tmp_path_factory.mktemp("client")) as made:
        yield made
