# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Protocol

from sift.kernel.content import ContentStore, Lack, Within
from sift.kernel.content.identity_counts import LackingPage
from sift.kernel.jobs import JobContext
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.quiet_hours import clock
from sift.kernel.media import FileFacts, FrameRequest
from sift.kernel.when import moment_of, wall
from sift.kernel.wiring import Part

PAGE = 1000


@dataclass(frozen=True, slots=True)
class Product:
    key: str
    label: str
    help: str
    switched_on: Callable[[], Awaitable[bool]]
    lack: Callable[[], Awaitable[Lack | None]]
    lacking_among: Callable[[Sequence[str]], Awaitable[set[str]]]
    build: Callable[[JobContext], Awaitable[None]]
    family: Family
    frames: Callable[[FileFacts], Awaitable[Sequence[FrameRequest]]] | None = None
    before_run: Callable[[], Awaitable[object]] | None = None
    governed_by: str | None = None
    made_while_off: bool = False
    doing: str | None = None
    again: bool = False
    settles_into: tuple[str, ...] = ()
    never_made: Lack | None = None
    cannot_run: Callable[[], Awaitable[str | None]] | None = None


@dataclass(frozen=True, slots=True)
class Reading:
    key: str
    label: str
    help: str
    doing: str
    job_type: str


class Machine(Protocol):
    async def answered(self) -> bool: ...

    async def measure(self) -> None: ...


class OnePass(Protocol):
    def prepared(
        self, asset_id: str, products: Sequence[Product], *, again: bool = False
    ) -> AbstractAsyncContextManager[None]: ...


class EachOnItsOwn:
    @asynccontextmanager
    async def prepared(
        self, asset_id: str, products: Sequence[Product], *, again: bool = False
    ) -> AsyncIterator[None]:
        yield


class AlreadyMeasured:
    async def answered(self) -> bool:
        return True

    async def measure(self) -> None:
        return None


class FolderPolicy(Protocol):
    async def folder_term(self, job_type: str, *, as_if_on: bool = False) -> Within | None: ...


async def _nobody_asks(_keys: Sequence[str]) -> None: ...


class ProductRegistry:
    def __init__(
        self,
        *,
        night_start: Callable[[], Awaitable[str]],
        quiet_opens: Callable[[], Awaitable[int]] | None = None,
        machine: Machine | None = None,
        measured_by: str | None = None,
        one_pass: OnePass | None = None,
        policy: FolderPolicy | None = None,
    ) -> None:
        self._products: dict[str, Product] = {}
        self._readings: list[Reading] = []
        self.night_start = night_start
        self.quiet_opens = quiet_opens or self._next_start
        self.machine: Machine = machine or AlreadyMeasured()
        self.measured_by = measured_by
        self.one_pass: OnePass = one_pass or EachOnItsOwn()
        self._policy = policy
        self.pressed: Callable[[Sequence[str]], Awaitable[None]] = _nobody_asks

    async def _next_start(self) -> int:
        start = clock(await self.night_start())
        moment = wall(time.time())
        begins = datetime.combine(moment.date(), start)
        if begins <= moment:
            begins += timedelta(days=1)
        return moment_of(begins)

    async def within(self, product: Product) -> Within | None:
        if self._policy is None or product.governed_by is None:
            return None
        return await self._policy.folder_term(product.governed_by, as_if_on=product.made_while_off)

    def register(self, product: Product) -> None:
        if product.key in self._products or any(one.key == product.key for one in self._readings):
            raise ValueError(f"a product named {product.key!r} is already registered")
        self._products[product.key] = product

    def get(self, key: str) -> Product | None:
        return self._products.get(key)

    def __iter__(self) -> Iterator[Product]:
        return iter(self._products.values())

    def keys(self) -> list[str]:
        return list(self._products)

    def register_reading(self, reading: Reading) -> None:
        if reading.key in self._products or any(one.key == reading.key for one in self._readings):
            raise ValueError(f"a pass named {reading.key!r} is already registered")
        self._readings.append(reading)

    def readings(self) -> list[Reading]:
        return list(self._readings)


PRODUCTS: Part[ProductRegistry] = Part("importing_products")


@dataclass(slots=True)
class Lacking:
    by_file: dict[str, list[str]] = field(default_factory=dict)

    def add(self, asset_id: str, product: str) -> None:
        self.by_file.setdefault(asset_id, []).append(product)


async def lacking_on_page(
    registry: ProductRegistry, keys: Sequence[str], asset_ids: Sequence[str], content: ContentStore
) -> Lacking:
    found = Lacking()
    for key in keys:
        product = registry.get(key)
        if product is None:
            continue
        given_up = await content.verdicted_among(key, asset_ids)
        lacking = await product.lacking_among(asset_ids)
        within = await registry.within(product)
        if within is not None:
            lacking &= await content.true_among(Lack("1", within=within), sorted(lacking))
        for asset_id in sorted(lacking):
            if asset_id not in given_up:
                found.add(asset_id, key)
    return found


async def unfinished_among(
    registry: ProductRegistry,
    content: ContentStore,
    asset_ids: Sequence[str],
    *,
    wanted: Callable[[str, Sequence[str]], Awaitable[set[str]]],
) -> set[str]:
    keys = [
        product.key
        for product in registry
        if await product.lack() is not None
        and (product.governed_by is not None or await product.switched_on())
    ]
    lacking = await lacking_on_page(registry, keys, asset_ids, content)
    unfinished: set[str] = set()
    for key in keys:
        files = [
            one
            for one, missing in lacking.by_file.items()
            if key in missing and one not in unfinished
        ]
        governed = registry.get(key).governed_by  # type: ignore[union-attr]
        if files:
            unfinished |= set(files) if governed is None else await wanted(governed, files)
    return unfinished


class Wanted(Protocol):
    async def allowed_among(self, job_type: str, asset_ids: Sequence[str]) -> set[str]: ...


class FinishedFiles:
    def __init__(self, registry: ProductRegistry, policy: Wanted, content: ContentStore) -> None:
        self._registry = registry
        self._policy = policy
        self._content = content

    async def unfinished_among(self, asset_ids: Sequence[str]) -> set[str]:
        return await unfinished_among(
            self._registry, self._content, asset_ids, wanted=self._policy.allowed_among
        )


async def lacking_files_page(
    registry: ProductRegistry,
    keys: Sequence[str],
    content: ContentStore,
    *,
    after: str | None,
    roots: Sequence[str] | None = None,
) -> LackingPage:
    _lacks, present = await _terms(registry, keys)
    return await content.lacking_page(
        [lack for _key, lack in present], after=after, limit=PAGE, roots=roots
    )


@dataclass(frozen=True, slots=True)
class Counted:
    each: dict[str, int]
    files: int


async def count_lacking(
    registry: ProductRegistry,
    content: ContentStore,
    keys: Sequence[str],
    ticked: Sequence[str],
    *,
    roots: Sequence[str] | None = None,
) -> Counted:
    lacks, present = await _terms(registry, keys)
    counted = await content.count_lacking(
        [lack for _key, lack in present],
        ticked=[key in ticked for key, _lack in present],
        roots=roots,
    )
    each = dict.fromkeys((product.key for product, _lack in lacks), 0)
    each.update((key, n) for (key, _lack), n in zip(present, counted.each, strict=True))
    return Counted(each=each, files=counted.files)


async def count_lacking_kept(
    registry: ProductRegistry,
    content: ContentStore,
    keys: Sequence[str],
    *,
    roots: Sequence[str] | None = None,
) -> Counted | None:
    lacks, present = await _terms(registry, keys)
    counted = await content.count_lacking_kept([lack for _key, lack in present], roots=roots)
    if counted is None:
        return None
    each = dict.fromkeys((product.key for product, _lack in lacks), 0)
    each.update((key, n) for (key, _lack), n in zip(present, counted.each, strict=True))
    return Counted(each=each, files=counted.files)


async def _terms(
    registry: ProductRegistry, keys: Sequence[str]
) -> tuple[list[tuple[Product, Lack | None]], list[tuple[str, Lack]]]:
    products = [product for key in keys if (product := registry.get(key)) is not None]
    lacks = [(product, await product.lack()) for product in products]
    present = [
        (product.key, replace(lack, product=product.key, within=await registry.within(product)))
        for product, lack in lacks
        if lack is not None
    ]
    return lacks, present


async def lacking_by_kind(
    registry: ProductRegistry,
    keys: Sequence[str],
    content: ContentStore,
    *,
    each: bool = False,
    roots: Sequence[str] | None = None,
) -> dict[str, int]:
    _lacks, present = await _terms(registry, keys)
    lacks = [lack for _key, lack in present]
    split = await content.count_lacking_by_kind(lacks, roots=roots, kept_only=True)
    return {kind: sum(one.each) if each else one.files for kind, one in split.items()}


async def files_lacking(
    registry: ProductRegistry,
    keys: Sequence[str],
    content: ContentStore,
    *,
    roots: Sequence[str] | None = None,
) -> int:
    return (await count_lacking(registry, content, keys, keys, roots=roots)).files
