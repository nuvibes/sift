# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.constraints import NO_FILTER, AllOf, AssetFilter, Where

_LEAF: dict[str, str] = {
    "person": "people",
    "tag": "tags",
    "site": "sites",
    "collection": "collections",
    "photo_set": "photo_sets",
    "song": "songs",
    "asset": "assets",
}


def related_filter(**named: str | None) -> AssetFilter:
    parts = tuple(
        Where(_LEAF[name], (value,)) for name, value in named.items() if value and name in _LEAF
    )
    unknown = set(named) - set(_LEAF)
    if unknown:
        raise ValueError(f"not a related-list parameter: {sorted(unknown)}")
    return AssetFilter(where=AllOf(parts)) if parts else NO_FILTER
