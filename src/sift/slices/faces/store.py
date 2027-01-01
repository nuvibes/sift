# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.faces.store_found import FoundStore
from sift.slices.faces.store_grouping import ByHandStore
from sift.slices.faces.store_kept import KeptStore
from sift.slices.faces.store_models import ModelsStore
from sift.slices.faces.store_pack_entries import PackEntriesStore
from sift.slices.faces.store_pairs import PairsStore
from sift.slices.faces.store_people import PeopleStore
from sift.slices.faces.store_piles import PilesStore
from sift.slices.faces.store_records import (
    NAMES_THE_FILE,
    PRODUCT,
    FiledOff,
    PassRecord,
    PersonFace,
    PileProposal,
    Remeasured,
    Ruling,
    Stamp,
    Standing,
    StoredTrack,
    clearest,
    now_ms,
)
from sift.slices.faces.store_references import ReferencesStore
from sift.slices.faces.store_refusals import RefusalsStore
from sift.slices.faces.store_removals import RemovalsStore
from sift.slices.faces.store_showing_others import ShowingOthersStore

__all__ = [
    "NAMES_THE_FILE",
    "PRODUCT",
    "FiledOff",
    "PassRecord",
    "PersonFace",
    "PileProposal",
    "Remeasured",
    "Ruling",
    "Stamp",
    "Standing",
    "Store",
    "StoredTrack",
    "clearest",
    "now_ms",
]


class Store(
    FoundStore,
    RemovalsStore,
    RefusalsStore,
    ShowingOthersStore,
    KeptStore,
    PilesStore,
    ByHandStore,
    ReferencesStore,
    PackEntriesStore,
    PairsStore,
    PeopleStore,
    ModelsStore,
):
    pass
