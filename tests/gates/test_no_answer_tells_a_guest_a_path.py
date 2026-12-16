# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a file sits on the disk is an admin's to know.

Every field a guest's answer can hold is read off the API description, and each one named like a
place is listed here with why it tells a guest none. A new one fails until it is listed.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from sift.main import create_app
from tests.gates.authz.seeds import Policy
from tests.gates.test_authz_matrix import MATRIX

pytestmark = [pytest.mark.gate, pytest.mark.unit]

#: A field's name that says it may hold a place on the disk.
_PLACE = re.compile(r"(^|_)(path|paths|where|location|locations|folder|directory|dir|root)($|_)")

#: Each such field a guest's answer can hold, and what it holds for a guest.
TOLD_NOTHING: dict[str, str] = {
    "AssetDetail.where": "None for a guest",
    "FolderDetail.root_id": "an id, which names nothing",
    "FolderView.rel_path": "empty for a guest; a folder they may see is told by its name",
    "FolderView.root_id": "an id, which names nothing",
    "LocalFile.path": "None for a guest, so their drag is a copy",
    "LocalFile.shared_path": "None for a guest, so their drag is a copy",
    "OrganizeCopy.location_id": "an id, which names nothing",
    "OrganizeCopy.path": "the file's name alone for a guest (`kernel.where`)",
    "Path.paths": "the pages somebody opened, on Insights",
}


def _fields(schema: Any, named: dict[str, Any], seen: set[str]) -> Iterator[str]:
    if isinstance(schema, list):
        for one in schema:
            yield from _fields(one, named, seen)
        return
    if not isinstance(schema, dict):
        return
    reference = str(schema.get("$ref", "")).rpartition("/")[2]
    if reference and reference not in seen:
        seen.add(reference)
        model = named[reference]
        for field in model.get("properties", {}):
            if _PLACE.search(field):
                yield f"{reference}.{field}"
        yield from _fields(model, named, seen)
    for key, value in schema.items():
        if key != "$ref":
            yield from _fields(value, named, seen)


def _told_to_a_guest() -> set[str]:
    described = create_app().openapi()
    named = described["components"]["schemas"]
    found: set[str] = set()
    for path, verbs in described["paths"].items():
        for verb, operation in verbs.items():
            case = MATRIX.get((verb.upper(), path))
            if case is None or case.policy is not Policy.ADMIN:
                found |= set(_fields(operation.get("responses", {}), named, set()))
    return found


def test_every_field_named_like_a_place_is_known_to_tell_a_guest_none() -> None:
    assert _told_to_a_guest() == set(TOLD_NOTHING)
