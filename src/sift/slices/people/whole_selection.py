# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, put on people or Sites or taken off them: what the task does with
each page.

A person or a Site taken off leaves one line in History, whose Undo puts every file back, however
many pages it took.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from sift.kernel.access import Repository
from sift.kernel.access.job_lines import Kept
from sift.kernel.access.made_person import press_putting_on
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.ledger import Actor
from sift.kernel.seams import ReindexSeam
from sift.kernel.selections import Action, Actions, Press, Words, words_of_one_thing
from sift.kernel.vocabulary import PEOPLE_ON_FILES_QUEUE
from sift.slices.people.off_files import OffFiles
from sift.slices.people.off_sites import OffSites
from sift.slices.people.service import PeopleService

PEOPLE: Final = "people"
SITES: Final = "sites"

PERSON_GONE: Final = "That person couldn't be found. The person may have been deleted."
SITE_GONE: Final = "That Site couldn't be found. It may have been deleted."


def _people_words(asked: Mapping[str, Any], *, done: bool) -> Words:
    people = asked["person_ids"]
    named = Kept("person", people[0], "a person") if len(people) == 1 else f"{len(people):,} people"
    put, took, stop = ("Added ", "Removed ", ".") if done else ("Add ", "Remove ", "")
    verb, onto = (put, "to") if asked["add"] else (took, "from")
    return Words(f" {onto} {{n}} file{stop}", f" {onto} {{n}} files{stop}", (verb, named))


def _site_words(asked: Mapping[str, Any], *, done: bool) -> Words:
    sites = asked["site_ids"]
    named = Kept("site", sites[0], "a Site") if len(sites) == 1 else f"{len(sites):,} Sites"
    return words_of_one_thing(named, asked, done=done)


async def _off_sites_of(
    press: Press, named: Mapping[str, str], off_sites: OffSites, access: Repository
) -> list[str]:
    """A page of the files off each Site, on the receipt its pages share; the files that came off."""
    unnamed = (await access.actionable_of(press.viewer, press.files)).hidden
    receipts = press.carried.setdefault("receipts", {})
    off: dict[str, None] = {}
    for site_id, name in named.items():
        done = await off_sites.take_off(
            press.viewer,
            site_id,
            name,
            press.files,
            unnamed=unnamed,
            longer=True,
            receipt=receipts.get(site_id, ""),
        )
        receipts[site_id] = done.decision_id
        off.update(dict.fromkeys(done.files))
    return list(off)


def register_actions(
    actions: Actions,
    *,
    service: PeopleService,
    off_files: OffFiles,
    off_sites: OffSites,
    access: Repository,
    reindexer: ReindexSeam,
) -> None:
    """Declare what may be done to a whole selection here. Called once, at start."""

    async def people(press: Press) -> Sequence[str]:
        # One deleted since the press is left out, and the task ends where every one was.
        named = {
            one: person.name
            for one in press.asked["person_ids"]
            if (person := await service.get_person(press.viewer, one)) is not None
        }
        if not named:
            raise JobFailedPermanently(PERSON_GONE)
        landed: list[str] = []
        if press.asked["add"]:
            put_on = await press_putting_on(
                service.database,
                PEOPLE_ON_FILES_QUEUE,
                press.viewer.id,
                begun=press.carried.get("put_on", ()),
            )
            await service.assign(
                press.files,
                list(named),
                actor=Actor.user(press.viewer.id),
                names=named,
                landed=landed,
                press=put_on,
            )
            press.carried["put_on"] = list(put_on.receipts.values())
            return list(dict.fromkeys(landed))
        unnamed = (await access.actionable_of(press.viewer, press.files)).hidden
        receipts = press.carried.setdefault("receipts", {})
        for one, name in named.items():
            done = await off_files.take_off_next(
                press.viewer,
                one,
                name,
                press.files,
                unnamed=unnamed,
                receipt=receipts.get(one, ""),
            )
            receipts[one] = done.decision_id
            landed += done.files
        return list(dict.fromkeys(landed))

    async def sites(press: Press) -> Sequence[str]:
        named = {
            one: site.name
            for one in press.asked["site_ids"]
            if (site := await access.visible_site(press.viewer, one)) is not None
        }
        if not named:
            raise JobFailedPermanently(SITE_GONE)
        if press.asked["add"]:
            return await service.file_under_sites(
                press.files,
                list(named.values()),
                actor=Actor.user(press.viewer.id),
                acts=press.carried.setdefault("acts", {}),
            )
        return await _off_sites_of(press, named, off_sites, access)

    for name, carry_out, words in ((PEOPLE, people, _people_words), (SITES, sites, _site_words)):
        actions.register(
            Action(
                name=name,
                admins_only=True,
                title=lambda asked, words=words: words(asked, done=False),  # type: ignore[misc]
                done=lambda asked, words=words: words(asked, done=True),  # type: ignore[misc]
                carry_out=carry_out,
                settle=reindexer.touched_many,
            )
        )
