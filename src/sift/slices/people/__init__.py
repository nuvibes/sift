# SPDX-License-Identifier: AGPL-3.0-or-later
"""People, Usernames and Sites: attribution as three things rather than one.

    Site       the site or source          Instagram, TikTok, a studio
    Username   one name on one site        a name on Instagram
    People     the human depicted          a person, across every site they appear on

They vary independently: one person holds usernames on five sites, one username posts several
people, one site hosts thousands of usernames.

The same name on two sites is **two usernames**: `UNIQUE(site_id, name)`, not `UNIQUE(name)`.

This slice owns no table: the access layer holds them, because a grant can name a person or a
site and its one resolver (name, alias, linked username) joins them.
"""

from __future__ import annotations

from sift.slices.people.deleting_task import register as register_deletes
from sift.slices.people.deleting_task import resume as resume_deletes
from sift.slices.people.enrich import PersonWriter, SiteWriter
from sift.slices.people.merge_task import register as register_handlers
from sift.slices.people.merge_task import resume as resume_merges
from sift.slices.people.off_files import OFF_FILES, OffFiles
from sift.slices.people.off_sites import OFF_SITES, OffSites
from sift.slices.people.on_files import OnFiles
from sift.slices.people.queue import UsernameQueue
from sift.slices.people.router import router
from sift.slices.people.service import (
    SERVICE,
    Alias,
    DuplicateAlias,
    PeopleService,
    Person,
    Site,
    Username,
)
from sift.slices.people.whole_selection import register_actions

__all__ = [
    "OFF_FILES",
    "OFF_SITES",
    "SERVICE",
    "Alias",
    "DuplicateAlias",
    "OffFiles",
    "OffSites",
    "OnFiles",
    "PeopleService",
    "Person",
    "PersonWriter",
    "Site",
    "SiteWriter",
    "Username",
    "UsernameQueue",
    "register_actions",
    "register_deletes",
    "register_handlers",
    "resume_deletes",
    "resume_merges",
    "router",
]
