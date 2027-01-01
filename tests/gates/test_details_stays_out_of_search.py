# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.access import search_index

pytestmark = [pytest.mark.gate, pytest.mark.unit]


_NOT_INDEXED = ("notes",)


def test_the_gathered_text_does_not_include_what_an_admin_wrote() -> None:
    gathered = search_index._TEXT_OF_NAMED.lower()

    for column in _NOT_INDEXED:
        assert f".{column}" not in gathered, (
            f"`{column}` has been added to the text the search index gathers. That makes what an "
            "admin wrote about somebody a way to FIND them, which is a bigger change than making "
            "it readable on their record and is not intended. If it is now wanted, delete this "
            "test in the same commit and say so."
        )


def test_the_gate_is_looking_at_the_right_statement() -> None:
    gathered = search_index._TEXT_OF_NAMED.lower()

    assert "assets" in gathered
    for indexed in ("al.alias", "t.name", "u.name"):
        assert indexed in gathered
