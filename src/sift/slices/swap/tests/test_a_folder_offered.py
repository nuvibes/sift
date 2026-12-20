# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder picked for a swap: it reaches every file under it, alongside any other pick, and a
folder kept out of swaps is named among what the picks leave out."""

from __future__ import annotations

import pytest

from sift.slices.swap import offer
from sift.slices.swap.models import Chosen
from sift.slices.swap.tests.test_offer import Library, _names, _NoFilters, library  # noqa: F401
from sift.slices.swap.weight import left_out

pytestmark = pytest.mark.unit


async def _beach_days(library: Library) -> None:  # noqa: F811
    """`f-beach` under the shoot folder, `f-morning` under it, `p1` in the one and `s1` in the
    other."""
    for folder, parent, path, name in (
        ("f-beach", "f1", "shoot/Beach days", "Beach days"),
        ("f-morning", "f-beach", "shoot/Beach days/Morning", "Morning"),
    ):
        await library.db.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, 'r1', ?, ?, ?)",
            (folder, parent, path, name),
        )
    for asset, folder in (("p1", "f-beach"), ("s1", "f-morning")):
        await library.db.execute(
            "UPDATE asset_locations SET folder_id = ? WHERE asset_id = ?",
            (folder, library.ids[asset]),
        )


async def test_a_folder_reaches_every_file_under_it_and_joins_the_other_picks(
    library: Library,  # noqa: F811
) -> None:
    await _beach_days(library)
    assert await _names(library, [Chosen(kind="folder", id="f-morning")]) == {"s1"}
    assert await _names(library, [Chosen(kind="folder", id="f-beach")]) == {"p1", "s1"}
    both = [Chosen(kind="folder", id="f-morning"), Chosen(kind="tag", id=library.ids["tag"])]
    assert await _names(library, both) == {"s1", "t1"}
    several = [Chosen(kind="folder", id="f-morning"), Chosen(kind="folder", id="f-beach")]
    assert await _names(library, several) == {"p1", "s1"}


async def test_a_folder_kept_out_of_swaps_is_named_with_what_it_keeps_back(
    library: Library,  # noqa: F811
) -> None:
    await _beach_days(library)
    await library.db.execute("UPDATE folders SET keep_from_swaps = 1 WHERE id = 'f-morning'")
    picked = [Chosen(kind="folder", id="f-beach"), Chosen(kind="folder", id="f-morning")]
    assert await _names(library, picked) == {"p1"}

    named, others = await left_out(library.access, library.db, _NoFilters(), library.admin, picked)
    assert [(one.kind, one.id, one.files) for one in named] == [("folder", "f-morning", 1)]
    assert others == 0, "what the named folder keeps back is not counted twice"
    weight = await offer.weigh(library.access, _NoFilters(), library.admin, picked)
    assert weight[0] == 1

    # A file kept out by its own mark, beside the folder but not under it, is still counted.
    await library.db.execute(
        "UPDATE assets SET keep_from_swaps = 1 WHERE id = ?", (library.ids["p1"],)
    )
    _named, others = await left_out(library.access, library.db, _NoFilters(), library.admin, picked)
    assert others == 1
