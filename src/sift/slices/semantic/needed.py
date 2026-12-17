# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which sets of models the libraries on this device read, so a set's files are removed only once
none of them does.

The model files are the device's, shared by every library; each library writes the sets it needs
into one note beside them whenever that changes. A set is unneeded only when every library this
device holds has written to the note and none names it: a library not opened since keeps its set.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path

from sift.kernel.config import LIBRARIES_MARK, Settings, libraries_folder
from sift.kernel.db import DATABASE_FILENAME
from sift.kernel.log import get_logger
from sift.kernel.whole_file import write_json_whole
from sift.slices.semantic import weights

log = get_logger(__name__)

#: The note, in this feature's corner of the model store.
NOTE = "libraries.json"

#: A library's own folder inside a libraries folder.
_DATA = "data"


def _key(data_dir: Path) -> str:
    """A library by its data folder, as a name that carries no path."""
    return hashlib.sha256(str(data_dir.resolve()).casefold().encode()).hexdigest()[:20]


def _note_path(settings: Settings) -> Path:
    return weights.store(settings).directory() / NOTE


def _read(settings: Settings) -> dict[str, list[str]]:
    try:
        written = json.loads(_note_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(written, dict):
        return {}
    return {
        str(key): [str(one) for one in value]
        for key, value in written.items()
        if isinstance(value, list)
    }


def libraries_here(data_dir: Path) -> set[str]:
    """Every library this device holds, by key: this one, the first, the members of the
    libraries folder and the ones its mark lists as kept elsewhere. Blocking."""
    folder = libraries_folder(data_dir)
    found = {data_dir}
    first = folder.parent / _DATA
    if (first / DATABASE_FILENAME).is_file():
        found.add(first)
    if folder.is_dir():
        found |= {entry / _DATA for entry in folder.iterdir() if (entry / _DATA).is_dir()}
    try:
        mark = json.loads((folder / LIBRARIES_MARK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mark = {}
    elsewhere = mark.get("elsewhere") if isinstance(mark, dict) else None
    for one in elsewhere if isinstance(elsewhere, list) else ():
        if isinstance(one, dict) and isinstance(one.get("data_dir"), str):
            found.add(Path(one["data_dir"]))
    return {_key(one) for one in found}


def note_needs(settings: Settings, families: Iterable[str]) -> None:
    """Write which sets this library reads or is describing with. Blocking."""
    needs = sorted(set(families))
    written = _read(settings)
    key = _key(settings.data_dir)
    if written.get(key) == needs:
        return
    written[key] = needs
    target = _note_path(settings)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json_whole(target, written)


def unneeded(settings: Settings, family: str) -> bool:
    """Whether no library on this device reads `family`: every one has said, and none names it."""
    written = _read(settings)
    here = libraries_here(settings.data_dir)
    if not here <= written.keys():
        return False
    return not any(family in written[key] for key in here)


def remove_files(settings: Settings, family: str) -> int:
    """Remove the files of a set no library needs, all but those another set shares (the
    vocabulary). Returns the bytes freed. Blocking."""
    if not unneeded(settings, family):
        return 0
    held = weights.store(settings)
    shared = {
        weight.id
        for other in weights.SETS
        if other != family
        for weight in weights.working_set(other)
    }
    freed = 0
    for weight in weights.working_set(family):
        path = held.path_of(weight)
        if weight.id in shared or not path.is_file():
            continue
        freed += path.stat().st_size
        # A model file Sift downloaded into its own store, never a file of the library.
        path.unlink()  # nosemgrep: sift-no-file-removal-outside-delete-trash
    log.info("semantic.models.removed", family=family, freed=freed)
    return freed
