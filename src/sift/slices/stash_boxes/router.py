# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import APIRouter

from sift.slices.stash_boxes import (
    router_boxes,
    router_ledger,
    router_links,
    router_matches,
    router_reconcile,
    router_scan,
)
from sift.slices.stash_boxes.match_words import _settled_words as _settled_words
from sift.slices.stash_boxes.router_base import _pack_slug as _pack_slug
from sift.slices.stash_boxes.router_links import _still_given as _still_given
from sift.slices.stash_boxes.router_matches import TAGGER as TAGGER
from sift.slices.stash_boxes.router_reconcile import _disagreement_view as _disagreement_view
from sift.slices.stash_boxes.router_scan import MOST_NAMED_FILES as MOST_NAMED_FILES

router = APIRouter(tags=["stash-boxes"])

for _act in (
    router_boxes,
    router_ledger,
    router_links,
    router_scan,
    router_matches,
    router_reconcile,
):
    router.routes.extend(_act.router.routes)
