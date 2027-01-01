# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Sequence
from dataclasses import replace

from sift.kernel.access import (
    Viewer,
    by_sift,
    count_files_filed_from,
    count_usernames_filed_from,
    decisions_for_files,
    filenames_for_nameless_usernames,
    filenames_of_unfiled_files,
    files_filed_under,
    files_in_post,
    filings_without_a_post,
    link_username_to_asset_in_post_on,
    link_username_to_asset_on,
    position_filed_from,
    seed_site_username_on,
    set_filing_post_on,
    set_username_numbers,
    username_for_number,
    usernames_filed_from,
)
from sift.kernel.db import Connection
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.kernel.vocabulary import VIA_FILENAME, VIA_METADATA, Subject
from sift.slices.suggestions.metadata import FIELDS
from sift.slices.suggestions.naming import (
    Posted,
    Username,
    fold,
    posted_in_filename,
    posts_among,
    username_and_number_in_filename,
)
from sift.slices.suggestions.service_base import (
    FILED_FROM_A_NAME,
    FILENAMES_QUEUE,
    FROM_FILENAME,
    FROM_METADATA,
    PAGE,
    SHOWN_PER_USERNAME,
    FiledFile,
    Filing,
    FilingGroup,
    MadeSet,
)
from sift.slices.suggestions.service_pictures import NOT_READ, MetadataRuleMixin

log = get_logger(__name__)

_NUMBER_HUNT = 5000

FILE_FIRST_PAGE = 50
FILE_MOST_PAGE = 2000


def _filed_sentence(filing: Filing) -> str:
    said = f"{filing.where.name} on {filing.where.site}"
    number = filing.number
    if number is None or number.via is None:
        return f"Sift added the file to {said} from the file's name"
    carries = (
        f"Sift added the file to {said}, because the file's name carries ID {filing.where.number}"
    )
    if number.agreed is None:
        return f"{carries}, which you typed onto the username"
    return (
        f"{carries}, which the {FIELDS[0]} and {FIELDS[1]} fields of {number.agreed} "
        f"pictures name as {filing.where.name}"
    )


def _posted_by_username(
    candidates: Sequence[tuple[str, str]],
) -> dict[Username, dict[str, list[str]]]:
    readings: list[tuple[str, Posted]] = []
    for asset_id, filename in candidates:
        posted = posted_in_filename(filename)
        if posted is not None:
            readings.append((asset_id, posted))
    numbers: dict[tuple[str, str], set[str]] = {}
    for _, posted in readings:
        if not posted.username:
            continue
        numbers.setdefault((posted.site, posted.username), set()).add(posted.number)
    disputed = {where for where, seen in numbers.items() if len(seen) > 1}
    return posts_among(
        (asset_id, posted)
        for asset_id, posted in readings
        if (posted.site, posted.username) not in disputed
    )


class FilenameRuleMixin(MetadataRuleMixin):
    async def _learn_username_numbers(self) -> int:
        candidates = await filenames_for_nameless_usernames(self._store.database, _NUMBER_HUNT)
        if not candidates:
            return 0
        found: dict[str, str] = {}
        disagreed: set[str] = set()
        for username_id, name, filename in candidates:
            pair = username_and_number_in_filename(filename)
            if pair is None:
                continue
            if fold(pair[0]) != fold(name):
                continue
            standing = found.setdefault(username_id, pair[1])
            if standing != pair[1]:
                disagreed.add(username_id)
        for username_id in disagreed:
            log.info("suggestions.username_number_disputed", username_id=username_id)
            found.pop(username_id, None)
        if not found:
            return 0
        return await set_username_numbers(self._store.database, found)

    async def file_from_filenames(self) -> int:
        candidates = await filenames_of_unfiled_files(self._store.database)
        if not candidates:
            return 0
        refused = await self._store.refused_filenames()
        if refused:
            candidates = [one for one in candidates if one[0] not in refused]
            if not candidates:
                return 0
        found = await in_turn(_posted_by_username, candidates)
        filed = 0
        waiting: list[tuple[str, str, int]] = []
        already = {
            (site, number): files for site, number, files in await self._store.waiting_numbers()
        }
        reads = await self.reads_pictures()
        for read, posts in found.items():
            here = [one for files in posts.values() for one in files]
            filing = await self._filing_for(
                read, here, unchanged=already.get((read.site, read.number)) == len(here)
            )
            if filing is None:
                waiting.append((read.site, read.number, len(here) if reads else NOT_READ))
                continue
            written, fresh = await self._file_under(filing, posts)
            filed += written
            for post_id, asset_ids in fresh:
                await self._set_from_post(filing.where, post_id, asset_ids)
        await self._store.remember_waiting_numbers(waiting)
        return filed

    async def _filing_for(
        self, where: Username, asset_ids: Sequence[str], *, unchanged: bool = False
    ) -> Filing | None:
        if where.name:
            return Filing(where=where, source=FROM_FILENAME)
        known = await username_for_number(
            self._store.database, site=where.site, number=where.number
        )
        if known is None and not unchanged:
            known = await self._learn_number(where, asset_ids)
        if known is None:
            log.info(
                "suggestions.username_number_unknown",
                site=where.site,
                number=where.number,
            )
            return None
        source = FROM_METADATA if known.via == VIA_METADATA else FROM_FILENAME
        return Filing(where=replace(where, name=known.name), source=source, number=known)

    async def _file_under(
        self, filing: Filing, posts: dict[str, list[str]]
    ) -> tuple[int, list[tuple[str, list[str]]]]:
        where = filing.where
        async with self._store.write() as connection:
            _, username_id = await seed_site_username_on(
                connection,
                site=where.site,
                name=where.name,
                number=where.number,
                made=by_sift(VIA_FILENAME),
            )
        written: list[str] = []
        fresh: list[tuple[str, list[str]]] = []
        waiting = list(posts.items())
        pacer = PagePacer(FILE_FIRST_PAGE, most=FILE_MOST_PAGE)
        while waiting:
            async with self._store.write() as connection:
                began = time.monotonic()
                taken = 0
                page: list[str] = []
                while waiting and taken < pacer.size:
                    post_id, asset_ids = waiting.pop(0)
                    taken += len(asset_ids)
                    landed, new_post = await self._file_post(
                        connection, filing, username_id, post_id, asset_ids
                    )
                    page += landed
                    if new_post:
                        fresh.append((post_id, landed))
                if page:
                    await self._record_filings(connection, filing, username_id, page)
            written += page
            pacer.held((time.monotonic() - began) * 1000)
            await asyncio.sleep(pacer.pause)
        if not written:  # pragma: no cover
            return 0, []
        log.info(
            "suggestions.filed",
            site=where.site,
            posts=len(posts),
            files=len(written),
            created=username_id,
        )
        return len(written), fresh

    async def _file_post(
        self,
        connection: Connection,
        filing: Filing,
        username_id: str,
        post_id: str,
        asset_ids: Sequence[str],
    ) -> tuple[list[str], bool]:
        known = (
            await files_in_post(self._store.database, username_id=username_id, post_id=post_id)
            if post_id
            else []
        )
        landed: list[str] = []
        for asset_id in asset_ids:
            if known or not post_id:
                wrote = await link_username_to_asset_on(
                    connection,
                    asset_id=asset_id,
                    username_id=username_id,
                    source=filing.source,
                )
            else:
                wrote = await link_username_to_asset_in_post_on(
                    connection,
                    asset_id=asset_id,
                    username_id=username_id,
                    post_id=post_id,
                    source=filing.source,
                )
            if wrote:
                landed.append(asset_id)
        return landed, bool(post_id and not known and landed)

    async def _record_filings(
        self, connection: Connection, filing: Filing, username_id: str, asset_ids: Sequence[str]
    ) -> None:
        if self._recorder is None:
            return
        title = _filed_sentence(filing)
        record: dict[str, object] = {
            "kind": "filed",
            "username_id": username_id,
            "site": filing.where.site,
        }
        if filing.number is not None and filing.number.via is not None:
            record["number"] = filing.where.number
            record["name"] = filing.where.name
            record["number_via"] = filing.number.via
            if filing.number.agreed is not None:
                record["fields"] = list(FIELDS)
                record["agreed"] = filing.number.agreed
        for asset_id in asset_ids:
            await self._recorder.record_on(
                connection,
                queue=FILENAMES_QUEUE,
                user_id=None,
                via=filing.source,
                title=title,
                detail=f"{title}.",
                payload=json.dumps({**record, "assets": [asset_id]}),
                subjects=[Subject(kind="asset", id=asset_id)],
                verb="filed",
                object=LedgerObject(
                    kind="username", id=username_id, name=filing.where.name or None
                ),
            )

    async def _set_from_post(
        self, where: Username, post_id: str, asset_ids: Sequence[str]
    ) -> str | None:
        if self._sets is None:
            return None
        made = await self._sets.derive(list(asset_ids), where.name)
        if made is None:
            return None
        await self._record_set(where, made, asset_ids)
        log.info("suggestions.post_set", photo_set=made.id, pictures=len(asset_ids))
        return made.id

    async def _record_set(self, where: Username, made: MadeSet, asset_ids: Sequence[str]) -> None:
        if self._recorder is None:
            return
        pictures = "picture" if len(asset_ids) == 1 else "pictures"
        said = f"{where.name} on {where.site}"
        async with self._store.write() as connection:
            await self._recorder.record_on(
                connection,
                queue=FILENAMES_QUEUE,
                user_id=None,
                via=VIA_FILENAME,
                title=f"Sift created the Photo Set {made.name} from {len(asset_ids)} {pictures} "
                "posted together",
                detail=f"{said} posted the {pictures} together, by the names of the files.",
                payload=json.dumps(
                    {
                        "kind": "post_set",
                        "photo_set_id": made.id,
                        "assets": list(asset_ids),
                    }
                ),
                subjects=[
                    Subject(kind="photo_set", id=made.id, name=made.name),
                    *(Subject(kind="asset", id=one) for one in asset_ids),
                ],
                verb="added",
            )

    async def take_back_set(self, photo_set_id: str, *, by: Viewer) -> bool:
        if self._sets is None:
            return False
        await self._sets.forget(photo_set_id, by)
        return True

    async def group_filings_into_posts(self) -> int:
        rows = await filings_without_a_post(self._store.database, FILED_FROM_A_NAME)
        if not rows:
            return 0
        under = {asset_id: username_id for asset_id, username_id, _ in rows}
        found = await in_turn(_posted_by_username, [(asset_id, name) for asset_id, _, name in rows])
        made = 0
        for read, posts in found.items():
            named = await self._filing_for(read, [], unchanged=True)
            if named is None:  # pragma: no cover
                continue
            where = named.where
            for post_id, asset_ids in posts.items():
                if not post_id:
                    continue
                owners = {under[one] for one in asset_ids}
                if len(owners) != 1:
                    continue
                username_id = owners.pop()
                async with self._store.write() as connection:
                    for asset_id in asset_ids:
                        await set_filing_post_on(
                            connection,
                            asset_id=asset_id,
                            username_id=username_id,
                            post_id=post_id,
                        )
                if await self._set_from_post(where, post_id, asset_ids) is not None:
                    made += 1
        log.info("suggestions.posts_caught_up", filings=len(rows), sets=made)
        return made

    async def filed_from_filenames(self, viewer: Viewer) -> int:
        return await count_files_filed_from(self._store.database, viewer, FILED_FROM_A_NAME)

    async def filing_position(self, viewer: Viewer, username_id: str) -> int | None:
        return await position_filed_from(
            self._store.database, viewer, FILED_FROM_A_NAME, username_id
        )

    async def filings_by_username(
        self, viewer: Viewer, *, limit: int = PAGE, offset: int = 0
    ) -> tuple[list[FilingGroup], int]:
        database = self._store.database
        total = await count_usernames_filed_from(database, viewer, FILED_FROM_A_NAME)
        found = await usernames_filed_from(
            database, viewer, FILED_FROM_A_NAME, limit=limit, offset=offset
        )
        files = {
            username_id: await files_filed_under(
                database,
                username_id=username_id,
                sources=FILED_FROM_A_NAME,
                limit=SHOWN_PER_USERNAME,
                stamp=viewer.cache_stamp,
            )
            for username_id, _name, _site, _person, _count in found
        }
        allowed = await self._access.visible_of(
            viewer, [asset_id for rows in files.values() for asset_id, _name, _art in rows]
        )
        decisions = await decisions_for_files(database, sorted(allowed), queue=FILENAMES_QUEUE)
        groups = [
            FilingGroup(
                username_id=username_id,
                name=name,
                site=site,
                person_id=person_id,
                files=count,
                shown=[
                    FiledFile(
                        asset_id=asset_id,
                        filename=name,
                        decision_id=decisions.get(asset_id),
                        art=art,
                    )
                    for asset_id, name, art in files[username_id]
                    if asset_id in allowed
                ],
            )
            for username_id, name, site, person_id, count in found
        ]
        return groups, total
