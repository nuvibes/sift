# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a recorded copy is really on the disk. Anything short of a definite "no" is a yes."""

from __future__ import annotations

import os
import zipfile
from functools import partial
from pathlib import Path
from typing import Protocol

from sift.kernel import lanes
from sift.kernel.content.identity_models import Location
from sift.kernel.long_paths import system_path
from sift.kernel.paths import is_absence


class Places(Protocol):
    """The part of the content store that says where a copy's bytes are."""

    async def path_of(self, location: Location) -> Path: ...

    async def container_path_of(self, location: Location) -> Path: ...


def gone(path: Path, root_abs: Path) -> bool:
    """Whether the disk says there is no such file. Blocking. Never `Path.exists()`, which is False
    for a path it may not look at; a share that is off is told apart by its code (`is_absence`)."""
    try:
        os.stat(system_path(path))
    except OSError as error:
        return is_absence(error, under=root_abs)
    return False


async def still_there(content: Places, location: Location, root_abs: Path) -> bool:
    """Whether the file is really at this path. A picture in an archive is asked of the archive, as
    `path_of` would PRODUCE a copy of it."""
    if location.inside_an_archive:
        return await member_still_there(content, location, root_abs)
    path = await content.path_of(location)
    return not await lanes.ask(path, partial(gone, path, root_abs))


async def member_still_there(content: Places, location: Location, root_abs: Path) -> bool:
    """Whether a picture is still inside the archive that holds it: the archive can be deleted, or
    the picture taken out of it. One that will not open now says nothing about absence."""
    archive = await content.container_path_of(location)

    def look() -> bool:
        try:
            with zipfile.ZipFile(system_path(archive)) as opened:
                opened.getinfo(location.member_path or "")
        except FileNotFoundError as error:
            return not is_absence(error, under=root_abs)
        except KeyError:
            return False
        except (OSError, zipfile.BadZipFile):
            return True
        return True

    return await lanes.ask(archive, look)
