# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.content import ContentStore, Lack, Owed, Within, owes_product
from sift.kernel.db import Connection


async def nobody(_connection: Connection) -> Mapping[str, Sequence[str]]:
    return {}


async def owed_of(store: ContentStore, product: str, lack: Lack) -> Owed:
    return (await store.owed({product: owes_product(lack, product)}, nobody))[product]


async def wanting(store: ContentStore, product: str, within: Within | None = None) -> int:
    owed = await owed_of(store, product, Lack("(1 = 0)", within=within))
    return owed.done + owed.waiting
