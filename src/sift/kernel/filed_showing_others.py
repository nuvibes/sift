# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files a pass filed for somebody whose faces say otherwise, in terms both the feature that reads
folders and the one that finds faces can use; neither may import the other."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FiledShowingOthers:
    """One such file: its faces are named as other people or refused as the person, and none is
    theirs. `waits` while a face on it carries no name yet."""

    asset_id: str
    person_id: str
    waits: bool


@dataclass(frozen=True, slots=True)
class FilesAnswered:
    """What one answer over such files did: how many it reached, and the receipt that undoes it."""

    changed: int
    decision_id: str = ""
    #: A long answer goes on as a task, which writes the receipt.
    running: bool = False
