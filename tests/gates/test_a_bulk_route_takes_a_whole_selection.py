# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every model that lists files takes a kept selection in the list's place, or says why it can't.

A wall's selection can be every file its filters match, which no list of ids in a request can be.
An action that takes only ids is one a person finds stops at a number, so a new model with
`asset_ids` fails here until it is built on `FilesAsked`, or is named below with its reason.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

import pytest

import sift.main  # noqa: F401 (imported so every slice's models are declared)
from sift.kernel.selections import FilesAsked
from sift.kernel.wire import Wire

pytestmark = [pytest.mark.gate]

#: An action whose size is held down by what it does, which its row in the menu says.
CAPPED: dict[str, str] = {
    "media_edit.models.CompressRequest": "each file is a new file and a task of its own",
    "organize.models.RenameBatchRequest": "the sheet shows every name before it is given",
    "swap.router_requests.AskForSwap": "a guest's request, which an admin reads through",
}

#: Not an action on a selection: a question a screen asks of the files it has, or an answer.
NOT_AN_ACTION: dict[str, str] = {
    "browse.models.MembershipAsk": "what the ticks of a picker read, for the files on screen",
    "delete.router.DeleteFollowed": "the files of a delete that a screen still shows",
    "faces.models_http.NamingAsk": "the faces of the files a person was just taken off",
    "insights.keep_router.KeptList": "an answer: the files of a Collection offered by a recap",
}

#: Actions that take ids alone so far.
IDS_ALONE: dict[str, str] = {
    "collections.models.ItemsWrite": "written a page at a time while the press waits",
    "delete.router.DeleteCheck": "asked of the files a delete is about to take",
    "delete.router.DeleteMany": "a task of its own, which carries the ids it was given",
    "importing.models.RunNowRequest": "a run is handed out a file at a time as it is pressed",
    "music.router.LookupFiles": "each file is a question to AcoustID, asked a few a second",
    "organize.models.MoveManyRequest": "a move to another disk is a task that carries its ids",
    "people.models.PeopleAssignment": "a removal answers with the receipts its Undo needs",
    "people.models.SiteAssignment": "a removal answers with the receipts its Undo needs",
    "photo_sets.models.ItemsWrite": "written a page at a time while the press waits",
    "songs.models.FilesWrite": "written a page at a time while the press waits",
    "vault.models.VaultMany": "a file going into Hidden leaves every wall as the press answers",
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
