# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.wiring import Part
from sift.slices.stash_boxes.adapter import EXACT as EXACT
from sift.slices.stash_boxes.asking import CACHE_DAYS as CACHE_DAYS
from sift.slices.stash_boxes.asking import KEPT_LOCAL as KEPT_LOCAL
from sift.slices.stash_boxes.asking import KEPT_LOCAL_INHERITED_WHY as KEPT_LOCAL_INHERITED_WHY
from sift.slices.stash_boxes.asking import KEPT_LOCAL_WHY as KEPT_LOCAL_WHY
from sift.slices.stash_boxes.asking import KeptLocal as KeptLocal
from sift.slices.stash_boxes.configured import Answer as Answer
from sift.slices.stash_boxes.configured import BoxView as BoxView
from sift.slices.stash_boxes.configured import Linked as Linked
from sift.slices.stash_boxes.configured import entry_page as entry_page
from sift.slices.stash_boxes.grades import SHORT_MS as SHORT_MS
from sift.slices.stash_boxes.grades import TIGHT_MS as TIGHT_MS
from sift.slices.stash_boxes.grades import Grade as Grade
from sift.slices.stash_boxes.grades import Match as Match
from sift.slices.stash_boxes.grades import grade_of as grade_of
from sift.slices.stash_boxes.grades import grade_unproven as grade_unproven
from sift.slices.stash_boxes.ledger import BoxLedger
from sift.slices.stash_boxes.ledger import LedgerKey as LedgerKey
from sift.slices.stash_boxes.ledger import LinkedSubject as LinkedSubject
from sift.slices.stash_boxes.ledger import Undecided as Undecided


class StashBoxService(BoxLedger):
    pass


SERVICE: Part[StashBoxService] = Part("stash_boxes")
