# SPDX-License-Identifier: AGPL-3.0-or-later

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
    async def path_of(self, location: Location) -> Path: ...

    async def container_path_of(self, location: Location) -> Path: ...


def gone(path: Path, root_abs: Path) -> bool:
    try:
        os.stat(system_path(path))
    except OSError as error:
        return is_absence(error, under=root_abs)
    return False


async def still_there(content: Places, location: Location, root_abs: Path) -> bool:
    if location.inside_an_archive:
        return await member_still_there(content, location, root_abs)
    path = await content.path_of(location)
    return not await lanes.ask(path, partial(gone, path, root_abs))


async def member_still_there(content: Places, location: Location, root_abs: Path) -> bool:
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
