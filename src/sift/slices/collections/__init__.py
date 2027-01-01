# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.collections.router import router
from sift.slices.collections.service import (
    SERVICE,
    Collection,
    CollectionService,
)
from sift.slices.collections.whole_selection import register_actions

__all__ = [
    "SERVICE",
    "Collection",
    "CollectionService",
    "register_actions",
    "router",
]
