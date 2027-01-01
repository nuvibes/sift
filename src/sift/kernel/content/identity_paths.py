# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
import json
import os
import re
import stat
from collections.abc import Mapping
from pathlib import Path, PureWindowsPath
from typing import Any

from sift.kernel.content.hashing import fingerprint
from sift.kernel.content.identity_models import DerivativeKind
from sift.kernel.content.mounts import storage_of
from sift.kernel.ids import is_id
from sift.kernel.long_paths import real_path, system_path
from sift.kernel.paths import PathEscape, confine


def check_rel_path(rel_path: str) -> str:
    if not rel_path:
        raise ValueError("a location needs a path within its root")
    if rel_path.startswith(("/", "\\")):
        raise ValueError(f"{rel_path!r} is absolute; a location's path is relative to its root")
    if "\x00" in rel_path:
        raise ValueError("a path cannot contain a null byte")
    if PureWindowsPath(rel_path).drive:
        # quirk: Joining a path that has a drive or a share of its own throws the root away on Windows
        raise ValueError(f"{rel_path!r} names a drive; a location's path is relative to its root")

    for segment in _SEPARATOR.split(rel_path):
        if segment in ("", ".", ".."):
            raise ValueError(f"{rel_path!r} is not a plain path within its root")

    return rel_path


@functools.lru_cache(maxsize=256)
def _resolved_root(root: str) -> tuple[Path, bool]:
    real = real_path(Path(root))
    return real, storage_of(real).remote


def _confine_to_root(candidate: Path, root: Path, location_id: str) -> Path:
    # quirk: An SMB client does not follow the server's links, so resolving a path on a share proves nothing
    real_root, remote = _resolved_root(str(root))
    if not remote:
        try:
            return confine(root, candidate)
        except PathEscape:
            raise ValueError(f"location {location_id} resolves outside its library root") from None
    inside = real_root.joinpath(*candidate.relative_to(root).parts)
    try:
        found = os.lstat(system_path(inside))
    except OSError:
        return inside
    linked = stat.S_ISLNK(found.st_mode) or bool(
        getattr(found, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )
    if linked:
        raise ValueError(f"location {location_id} resolves outside its library root")
    return inside


def _confine_to_cache(candidate: Path, cache_dir: Path) -> Path:
    try:
        return confine(cache_dir, candidate)
    except PathEscape:
        raise ValueError("a derivative resolves outside the cache directory") from None


def _confined_cache_file(candidate: Path, cache_dir: Path) -> Path | None:
    resolved = _confine_to_cache(candidate, cache_dir)
    return resolved if os.path.isfile(system_path(resolved)) else None


_SEPARATOR = re.compile(r"[/\\]")

_EXTENSION = re.compile(r"^[a-z0-9]{1,8}$")


def params_key(params: Mapping[str, Any] | None) -> str:
    return json.dumps(dict(params or {}), sort_keys=True, separators=(",", ":"))


def derivative_relpath(
    asset_id: str,
    kind: DerivativeKind,
    *,
    extension: str,
    params: Mapping[str, Any] | None = None,
) -> str:
    if not is_id(asset_id):
        raise ValueError(f"{asset_id!r} is not an asset id")
    if not _EXTENSION.match(extension):
        raise ValueError(
            f"{extension!r} is not a file extension. It goes in a path, so it is deliberately "
            "restricted to lowercase letters and digits."
        )

    key = params_key(params)
    name = kind.value if key == "{}" else f"{kind.value}-{fingerprint(key)}"
    tail = asset_id[-4:]
    return f"{tail[:2]}/{tail[2:]}/{asset_id}/{name}.{extension}"
