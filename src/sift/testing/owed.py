# SPDX-License-Identifier: AGPL-3.0-or-later
"""One product's files, counted at one moment, with no job about any of them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.content import ContentStore, Lack, Owed, Within, owes_product
from sift.kernel.db import Connection


async def nobody(_connection: Connection) -> Mapping[str, Sequence[str]]:
    """No job is about any file."""
    return {}


async def owed_of(store: ContentStore, product: str, lack: Lack) -> Owed:
    """What this product has done, left and coming, its files lacking it by `lack`."""
    return (await store.owed({product: owes_product(lack, product)}, nobody))[product]


async def wanting(store: ContentStore, product: str, within: Within | None = None) -> int:
    """How many files want this product, done or not."""
    owed = await owed_of(store, product, Lack("(1 = 0)", within=within))
    return owed.done + owed.waiting
