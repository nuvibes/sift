# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version

__all__ = ["app_version", "release_of"]


def app_version() -> str:
    try:
        return package_version("sift")
    except PackageNotFoundError:
        return ""


_RELEASE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def release_of(text: str) -> tuple[int, int, int] | None:
    found = _RELEASE.match(text.strip())
    if found is None:
        return None
    return int(found[1]), int(found[2]), int(found[3])
