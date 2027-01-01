# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable, Iterator

import pytest

import sift.main  # noqa: F401
from sift.kernel.selections import FilesAsked
from sift.kernel.wire import Wire

pytestmark = [pytest.mark.gate]

CAPPED: dict[str, str] = {
    "media_edit.models.CompressRequest": "each file is a new file and a task of its own",
    "organize.models.RenameBatchRequest": "the sheet shows every name before it is given",
    "swap.router_requests.AskForSwap": "a guest's request, which an admin reads through",
}

NOT_AN_ACTION: dict[str, str] = {
    "delete.router.DeleteFollowed": "the files of a delete that a screen still shows",
    "faces.models_http.NamingAsk": "the faces of the files a person was just taken off",
    "insights.keep_router.KeptList": "an answer: the files of a Collection offered by a recap",
}

IDS_ALONE: dict[str, str] = {
    "importing.models.RunNowRequest": "a run is handed out a file at a time as it is pressed",
    "music.router.LookupFiles": "each file is a question to AcoustID, asked a few a second",
}


def _every(base: type[Wire]) -> Iterator[type[Wire]]:
    for one in base.__subclasses__():
        yield one
        yield from _every(one)


def _name(model: type[Wire]) -> str:
    return f"{model.__module__.removeprefix('sift.slices.')}.{model.__name__}"


def takes_ids_alone(models: Iterable[type[Wire]]) -> set[str]:
    return {
        _name(one)
        for one in models
        if "asset_ids" in one.model_fields and not issubclass(one, FilesAsked)
    }


def _shipped() -> list[type[Wire]]:
    return [one for one in _every(Wire) if one.__module__.startswith("sift.slices.")]


def test_every_list_of_files_can_be_a_whole_selection() -> None:
    found = takes_ids_alone(_shipped())
    said = {**CAPPED, **NOT_AN_ACTION, **IDS_ALONE}

    assert not found - set(said), (
        "these take a list of files and not a selection of everything a wall matches: "
        f"{sorted(found - set(said))}. Build each on FilesAsked and hand the selection to a task"
        " (kernel/selections), or name it above with what holds its size down"
    )
    assert not set(said) - found, f"named above and not there: {sorted(set(said) - found)}"


def test_the_gate_sees_a_model_that_takes_ids_alone() -> None:
    class Forgotten(Wire):
        asset_ids: list[str]

    class Taken(FilesAsked):
        add: bool = True

    assert takes_ids_alone([Forgotten, Taken]) == {_name(Forgotten)}
