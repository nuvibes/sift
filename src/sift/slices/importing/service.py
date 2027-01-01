# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.content import (
    ContentStore,
    Within,
    wanted_by_both,
    wanted_inside,
    wanted_outside,
)
from sift.kernel.log import get_logger
from sift.kernel.seams import SettingsSeam
from sift.kernel.settings_registry import get_retired
from sift.kernel.wiring import Part
from sift.slices.importing.store import RootPreferences

log = get_logger(__name__)

SERVICE: Part[ImportPolicy] = Part("importing")


class ImportPolicy:
    def __init__(
        self,
        *,
        settings: SettingsSeam,
        content: ContentStore,
        roots: RootPreferences,
        gates: Mapping[str, Sequence[str]],
        overridable: Sequence[str],
    ) -> None:
        self._settings = settings
        self._content = content
        self._roots = roots
        self._gates = {job: tuple(keys) for job, keys in gates.items()}
        self._overridable = tuple(overridable)

    @property
    def gates(self) -> Mapping[str, Sequence[str]]:
        return self._gates

    def keys(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for keys in self._gates.values():
            for key in keys:
                seen.setdefault(key, None)
        return tuple(seen)

    def overridable(self) -> tuple[str, ...]:
        gated = set(self.keys())
        return tuple(key for key in self._overridable if key in gated)

    async def allows(
        self, job_type: str, asset_id: str | None = None, *, pressed: bool = False
    ) -> bool:
        return await self.refused_by(job_type, asset_id, pressed=pressed) is None

    async def allowed_among(self, job_type: str, asset_ids: Sequence[str]) -> set[str]:
        keys = self._asked(job_type, pressed=False)
        if not keys:
            return set(asset_ids)
        places = await self._content.locations_of(list(asset_ids))
        holding = {
            one: frozenset(place.root_id for place in places.get(one, [])) for one in asset_ids
        }
        says = await self._roots.for_roots(sorted(frozenset().union(*holding.values())))
        wanted = {
            roots: await self._first_refusal(job_type, keys, [says[root] for root in sorted(roots)])
            is None
            for roots in set(holding.values())
        }
        return {one for one, roots in holding.items() if wanted[roots]}

    async def refused_by(
        self, job_type: str, asset_id: str | None = None, *, pressed: bool = False
    ) -> str | None:
        keys = self._asked(job_type, pressed=pressed)
        if not keys:
            return None
        overrides = await self._overrides_for(asset_id)
        return await self._first_refusal(job_type, keys, overrides, asset_id=asset_id)

    async def allows_for_root(self, job_type: str, root_id: str) -> bool:
        keys = self._asked(job_type, pressed=False)
        if not keys:
            return True
        found = await self._roots.for_roots([root_id])
        refused = await self._first_refusal(job_type, keys, list(found.values()), root_id=root_id)
        return refused is None

    def _asked(self, job_type: str, *, pressed: bool) -> tuple[str, ...]:
        keys = self._gates.get(job_type, ())
        if pressed:
            return tuple(key for key in keys if get_retired(key) is None)
        return tuple(keys)

    async def _first_refusal(
        self,
        job_type: str,
        keys: Sequence[str],
        overrides: Sequence[Mapping[str, object]],
        **about: str | None,
    ) -> str | None:
        for key in keys:
            if not await self._on(key, overrides):
                log.info("importing.skipped", job=job_type, because=key, **about)
                return key
        return None

    async def wanted_anywhere(self, job_type: str) -> bool:
        for key in self._asked(job_type, pressed=True):
            if await self._settings.get_app(key):
                continue
            _refusing, allowing = await self._roots.answering(key)
            if not allowing:
                return False
        return True

    async def folder_term(self, job_type: str, *, as_if_on: bool = False) -> Within | None:
        outside: list[list[str]] = []
        inside: list[list[str]] = []
        for key in self._asked(job_type, pressed=True):
            refusing, allowing = await self._roots.answering(key)
            if allowing and not as_if_on and not await self._settings.get_app(key):
                inside.append(allowing)
            else:
                outside.append(refusing)
        return wanted_by_both(wanted_outside(outside), wanted_inside(inside))

    async def _on(self, key: str, overrides: Sequence[Mapping[str, object]]) -> bool:
        answered = [bool(one[key]) for one in overrides if key in one]
        if any(answered):
            return True
        if answered and len(answered) == len(overrides):
            return False
        return bool(await self._settings.get_app(key))

    async def _overrides_for(self, asset_id: str | None) -> list[Mapping[str, object]]:
        if asset_id is None:
            return []
        places = await self._content.locations(asset_id)
        if not places:
            return []
        found = await self._roots.for_roots(place.root_id for place in places)
        return list(found.values())
