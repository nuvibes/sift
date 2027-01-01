# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sift.kernel.config import Settings
from sift.kernel.ml.weights import Weight, WeightStore


@dataclass(frozen=True, slots=True)
class Offer:
    key: str
    feature: str
    purpose: str
    namespace: str
    weights: tuple[Weight, ...]
    switch: str
    device_key: str
    chooses: Mapping[str, Any] = field(default_factory=dict)
    note: str = ""

    @property
    def download_bytes(self) -> int:
        return sum(one.archive_bytes or one.size_bytes for one in self.weights)

    def store(self, settings: Settings) -> WeightStore:
        return WeightStore(settings, self.namespace)

    def missing(self, settings: Settings) -> list[Weight]:
        store = self.store(settings)
        return [one for one in self.weights if not store.installed(one)]

    def any_installed(self, settings: Settings) -> bool:
        directory = self.store(settings).directory()
        return directory.is_dir() and any(directory.glob("*.onnx"))


_OFFERS: dict[str, Offer] = {}


def register_offer(offer: Offer) -> None:
    _OFFERS[offer.key] = offer


def offers() -> tuple[Offer, ...]:
    return tuple(_OFFERS.values())
