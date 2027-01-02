# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from sift.kernel.access import visibility_moving
from sift.kernel.access.sites import SITE_REACH

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted

PREFIX = "visibility_of_"
OBJECT = "object_id"
_SITES = (
    (PREFIX + "sites_above", SITE_REACH),
    (PREFIX + "sites_then", visibility_moving.REACH_THEN),
    (PREFIX + "sites_listed", visibility_moving.REACH_LISTED),
)


def named(one: Counted) -> Counted:
    if one.source.isidentifier():
        return one
    return replace(one, source=PREFIX + one.kind + one.moment, column=OBJECT)


def all_named(kinds: Sequence[Counted]) -> list[Counted]:
    return [named(one) for one in kinds]


def _shared(text: str) -> str:
    for name, body in _SITES:
        text = text.replace(f"({body})", name)
    return text


def views(kinds: Sequence[Counted]) -> list[tuple[str, str]]:
    made = {name: f"CREATE VIEW {name} AS {body}" for name, body in _SITES}
    then, listed = visibility_moving.as_it_was(kinds), visibility_moving.as_listed(kinds)
    for one in (*kinds, *then, *listed):
        name = named(one).source
        if name != one.source:
            body = _shared(one.source.removeprefix("(").removesuffix(")"))
            made[name] = f"CREATE VIEW {name} (asset_id, {OBJECT}) AS {body}"
    return list(made.items())
