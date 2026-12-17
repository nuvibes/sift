# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each feature takes in the one press that downloads every model, declared at import:
the press (`slices/performance`) knows no feature and reads only this table."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sift.kernel.config import Settings
from sift.kernel.ml.weights import Weight, WeightStore


@dataclass(frozen=True, slots=True)
class Offer:
    """One feature's part of the press."""

    key: str
    feature: str
    purpose: str
    namespace: str
    weights: tuple[Weight, ...]
    switch: str
    """The setting that turns the feature on, written once its files are in."""
    device_key: str
    chooses: Mapping[str, Any] = field(default_factory=dict)
    """Settings the press writes before it fetches, so the files fetched are the ones used."""
    note: str = ""
    """Anything a person has to know before pressing, such as a licence that limits use."""

    @property
    def download_bytes(self) -> int:
        """What comes down the wire: an archive's size where a file travels inside one."""
        return sum(one.archive_bytes or one.size_bytes for one in self.weights)

    def store(self, settings: Settings) -> WeightStore:
        return WeightStore(settings, self.namespace)

    def missing(self, settings: Settings) -> list[Weight]:
        """The files of the press not yet on this device."""
        store = self.store(settings)
        return [one for one in self.weights if not store.installed(one)]

    def any_installed(self, settings: Settings) -> bool:
        """Whether this feature has any model at all here, whichever set it is."""
        directory = self.store(settings).directory()
        return directory.is_dir() and any(directory.glob("*.onnx"))


_OFFERS: dict[str, Offer] = {}


def register_offer(offer: Offer) -> None:
    """Declare a feature's part, once, at import. A second declaration replaces the first, so a
    test that imports a feature twice reads the same table."""
    _OFFERS[offer.key] = offer


def offers() -> tuple[Offer, ...]:
    """Every part, in the order they were declared."""
    return tuple(_OFFERS.values())
