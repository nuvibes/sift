# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.records import FoundRecord, Subject
from sift.kernel.site_icons import every
from sift.slices.stash_boxes.router import _pack_slug


def _one_in_the_pack() -> tuple[str, str]:
    for entry in every():
        if entry.hosts:
            return entry.slug, sorted(entry.hosts)[0]
    pytest.skip("the pack ships with no entries in this tree")  # pragma: no cover


def _found(subject: Subject, name: str, links: list[str] | None = None) -> FoundRecord:
    return FoundRecord(
        source_id="box-1",
        remote_id="r-1",
        subject=subject,
        name=name,
        fields={} if links is None else {"links": links},
    )


def test_a_found_site_is_matched_to_the_pack_by_its_address() -> None:
    slug, host = _one_in_the_pack()

    assert _pack_slug(_found(Subject.SITE, "Quillhouse", [f"https://{host}/"])) == slug


def test_a_page_on_another_site_never_gives_a_studio_that_sites_logo() -> None:
    _, host = _one_in_the_pack()

    assert _pack_slug(_found(Subject.SITE, "Quillhouse", [f"https://{host}/quillhouse"])) is None


def test_a_found_site_with_no_address_is_matched_by_what_it_is_called() -> None:
    slug, _ = _one_in_the_pack()
    named = next(one.name for one in every() if one.slug == slug)

    assert _pack_slug(_found(Subject.SITE, named)) == slug


def test_a_link_to_a_database_never_gives_a_site_the_databases_logo() -> None:
    slug, host = _one_in_the_pack()

    assert (
        _pack_slug(
            _found(
                Subject.SITE,
                "Quillhouse",
                ["https://theporndb.net/sites/quillhouse", f"https://{host}/"],
            )
        )
        == slug
    )
    assert (
        _pack_slug(_found(Subject.SITE, "Quillhouse", ["https://stashdb.org/studios/abc"])) is None
    )
    assert _pack_slug(_found(Subject.SITE, "Quillhouse", ["https://stashdb.org/"])) is None


def test_a_site_the_pack_has_never_heard_of_draws_what_it_always_drew() -> None:
    assert _pack_slug(_found(Subject.SITE, "Quillhouse", ["https://quillhouse.invalid/"])) is None


def test_a_person_is_never_looked_up_in_a_pack_of_site_logos() -> None:
    _, host = _one_in_the_pack()

    assert _pack_slug(_found(Subject.PERSON, "Ada Lumen", [f"https://{host}/"])) is None


def test_a_withheld_entry_names_no_picture() -> None:
    assert _pack_slug(_found(Subject.SITE, "Studio", [])) is None
