# SPDX-License-Identifier: AGPL-3.0-or-later
"""A copy that came out over the size asked for: what it is called and what its task says."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import PurePosixPath

from sift.kernel.access import Viewer
from sift.kernel.access.job_lines import Kept, Run
from sift.kernel.library_write import Staged
from sift.kernel.naming import MOST_COLLISIONS, numbered
from sift.kernel.seams import LibraryWriteSeam
from sift.kernel.sizes import size_said
from sift.slices.media_edit.refusals import ProductionFailed

#: The size `Target.label` ends a copy's name with.
_ASKED = re.compile(r"-\d+(?:\.\d+)?MB$")


def named_for_its_size(filename: str, size: int) -> str:
    """`clip-8MB.mp4` that came out at 30 MB is `clip-30MB.mp4`."""
    stem, _, kind = filename.rpartition(".")
    return f"{_ASKED.sub('', stem)}-{size_said(size).replace(' ', '')}.{kind}"


async def renamed_for_its_size(
    writer: LibraryWriteSeam, staged: Staged, *, size: int, actor: Viewer
) -> Staged:
    """The same scratch file, claimed under a free name that states the size it really is."""
    wanted = named_for_its_size(staged.filename, size)
    stem, _, kind = wanted.rpartition(".")
    for nth in range(MOST_COLLISIONS + 1):
        name = f"{numbered(stem, nth)}.{kind}" if nth else wanted
        if not await writer.name_taken_beside(
            staged.asset_id, filename=name, actor=actor, location_id=staged.location_id
        ):
            rel_path = PurePosixPath(staged.rel_path).with_name(name).as_posix()
            return replace(staged, filename=name, rel_path=rel_path)
    raise ProductionFailed(
        f"There's already a file called \u2018{wanted}\u2019 in the same folder. Rename or move "
        "that file, then compress the original again."
    )


def missed_note(source_id: str, copy_id: str, *, asked: int, reached: int) -> list[Run]:
    """What the task says it did, naming both files."""
    target, weighs = size_said(asked), size_said(reached)
    return [
        "Sift couldn't compress ",
        Kept("asset", source_id, "the original"),
        f" to {target}. The smallest copy Sift could create, ",
        Kept("asset", copy_id, "the new file"),
        f", is {weighs if weighs != target else f'slightly over {target}'}.",
    ]
