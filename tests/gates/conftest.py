# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.gates.client_copy import ClientCopy, copied


@pytest.fixture(scope="session")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ClientCopy]:
    with copied(tmp_path_factory.mktemp("client")) as made:
        yield made
