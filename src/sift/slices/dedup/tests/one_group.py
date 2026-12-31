# SPDX-License-Identifier: AGPL-3.0-or-later
"""One group of duplicates settled, as a press on it alone."""

from __future__ import annotations

from sift.kernel.access.viewer import Viewer
from sift.slices.dedup.grouping import Group
from sift.slices.dedup.service import DedupService, KeptNotThere, Settled


async def settle_group(service: DedupService, group: Group, *, keep: str, actor: Viewer) -> Settled:
    """What became of it; `KeptNotThere` where its file to keep is not on the disk."""
    (settled,) = await service.settle_groups([(group, keep)], actor=actor)
    if settled is None:
        raise KeptNotThere("nothing was deleted")
    return settled
