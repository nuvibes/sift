# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import inspect

import pytest

from sift.kernel.access.constraints import ENTITY_FACETS
from sift.kernel.access.entity_facets import ENTITY_SPANS
from sift.kernel.access.repository.assets import FACETS
from sift.kernel.records import Subject, every_field, field
from sift.slices.collections.router import CollectionsNarrowing
from sift.slices.people.router import PeopleNarrowing, SitesNarrowing
from sift.slices.photo_sets.router import PhotoSetsNarrowing
from sift.slices.songs.router import SongsNarrowing
from sift.slices.tags_ratings.router import TagsNarrowing

pytestmark = [pytest.mark.gate, pytest.mark.unit]

FILE_TOKENS = {"release_date": "released"}

PRESENCE = frozenset(
    {
        "linked",
        "enriched",
        "enrichment",
        "cover",
        "usernames",
        "mine",
        "sharing",
        "created",
        "disagrees",
    }
)

OWN_TAGS = frozenset({("collection", "tags"), ("photo_set", "tags")})

OPINIONS = frozenset({"rating", "fav"})

NARROWINGS = {
    "person": PeopleNarrowing,
    "site": SitesNarrowing,
    "tag": TagsNarrowing,
    "collection": CollectionsNarrowing,
    "photo_set": PhotoSetsNarrowing,
    "song": SongsNarrowing,
}


def test_every_faceted_field_has_somewhere_to_be_counted_from() -> None:
    missing = []
    for one in every_field():
        if not one.faceted:
            continue
        if one.subject is Subject.ASSET:
            token = FILE_TOKENS.get(one.key, one.key)
            if token not in FACETS:
                missing.append(f"asset.{one.key} (as {token!r}) is in no FACETS entry")
            continue
        wall = ENTITY_FACETS.get(one.subject.value, {})
        if one.key not in wall:
            missing.append(f"{one.subject.value}.{one.key} is in no ENTITY_FACETS entry")

    assert not missing, (
        "\nThese fields are declared faceted and nothing says how to count them. The panel offers\n"
        "the dimension and the route refuses it.\n\n  " + "\n  ".join(missing) + "\n"
    )


def test_every_entity_facet_names_a_faceted_field_or_is_a_presence() -> None:
    stray = []
    for noun, facets in ENTITY_FACETS.items():
        subject = Subject(noun) if noun in {one.value for one in Subject} else None
        for key in facets:
            if key in PRESENCE or key in OPINIONS or (noun, key) in OWN_TAGS:
                continue
            if subject is None:
                stray.append(f"{noun}.{key} is not a presence facet and {noun} has no record")
                continue
            declared = field(subject, key)
            if declared is None:
                stray.append(f"{noun}.{key} names no declared field")
            elif not declared.faceted:
                stray.append(f"{noun}.{key} names a field that is not declared faceted")

    assert not stray, (
        "\nThese are counted along a dimension the registry does not declare as one. Either the\n"
        "field needs `faceted=True` or the entry is left over from a rename.\n\n  "
        + "\n  ".join(stray)
        + "\n"
    )


def test_every_wall_reads_exactly_the_parameters_its_facets_are_keyed_by() -> None:
    apart = []
    for noun, narrowing in NARROWINGS.items():
        declared = set(inspect.signature(narrowing.__init__).parameters) - {"self"}
        carried = set(narrowing().picks)
        keyed = set(ENTITY_FACETS[noun]) | set(ENTITY_SPANS[noun])
        if declared != keyed:
            apart.append(f"{noun}: route reads {sorted(declared)}, facets are {sorted(keyed)}")
        if carried != declared:
            apart.append(f"{noun}: route declares {sorted(declared)} and passes {sorted(carried)}")

    assert not apart, (
        "\nThese walls' routes and their facets name different things.\n\n  "
        + "\n  ".join(apart)
        + "\n"
    )
