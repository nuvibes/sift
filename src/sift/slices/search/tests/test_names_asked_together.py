# SPDX-License-Identifier: AGPL-3.0-or-later
"""Any of several names of one dimension, or none of them, is asked as one list of them."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.kernel.access import AllOf, AnyOf, Not, Where
from sift.kernel.access import Node as Constraint
from sift.slices.search.filter_compiler import FilterCompiler
from sift.slices.search.filter_fields import Field
from sift.slices.search.filters import parse

_FOUND: dict[Field, dict[str, tuple[str, ...]]] = {
    Field.TAGS: {"beach": ("t1",), "city": ("t2", "t3"), "nowhere": ()},
    Field.PEOPLE: {"beach": ("p1",)},
}
_BOTH = Where("tags", ("t1", "t2", "t3"))


@pytest.mark.parametrize(
    ("asked", "conditions"),
    [
        ("-tags:beach -tags:city", AllOf((Not(_BOTH),))),
        ("tags:beach OR tags:city", AnyOf((_BOTH,))),
        ("tags:beach OR tags:nowhere", AnyOf((Where("tags", ("t1",)),))),
        # Every one of them is not any one of them.
        ("tags:beach tags:city", AllOf((Where("tags", ("t1",)), Where("tags", ("t2", "t3"))))),
        # One dimension's names are not another's.
        (
            "-tags:beach -people:beach fav:yes -tags:city",
            AllOf((Not(Where("people", ("p1",))), Not(_BOTH), Where("favorite"))),
        ),
        (
            "-tags:beach OR tags:city",
            AnyOf((Not(Where("tags", ("t1",))), Where("tags", ("t2", "t3")))),
        ),
    ],
)
def test_several_names_are_one_list(asked: str, conditions: Constraint) -> None:
    compiler = FilterCompiler(cast(Any, SimpleNamespace()))
    where = parse({"q": asked}).where
    assert compiler._build(where, _FOUND, [], now=0, admin=True) == conditions
