# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.access.catalog import by_user
from sift.kernel.access.creator_studios import (
    Signs,
    Turned,
    Verdict,
    answered,
    box_sites,
    keep_as_site,
    put_back,
    signs_of,
    turn_into_username,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class StudioQuestion:
    site_id: str
    name: str
    files: int
    scenes: int
    credited: int
    others: int
    site: str
    handle: str
    store: bool


def _question(signs: Signs) -> StudioQuestion | None:
    home = signs.reading.home
    if signs.reading.verdict is not Verdict.ASK or home is None or not signs.files:
        return None
    return StudioQuestion(
        site_id=signs.site_id,
        name=signs.name,
        files=signs.files,
        scenes=signs.reading.scenes,
        credited=signs.reading.credited,
        others=signs.reading.others,
        site=home.site,
        handle=home.handle,
        store=signs.reading.store,
    )


class CreatorStudios:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def questions(self) -> list[StudioQuestion]:
        out: list[StudioQuestion] = []
        async with self._db.read() as connection:
            for signs in await box_sites(connection):
                question = _question(signs)
                if question is not None and not await answered(connection, signs.name):
                    out.append(question)
        return out

    async def turn(self, site_id: str, user_id: str) -> Turned | None:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            signs = await signs_of(connection, site_id)
            if signs is None or _question(signs) is None or await answered(connection, signs.name):
                return None
            turned = await turn_into_username(
                connection, signs, made=by_user(user_id), actor=Actor.user(user_id)
            )
        if turned is not None:  # pragma: no branch
            log.info("creator_studios.turned", files=turned.files, site_gone=turned.site_gone)
        return turned

    async def keep(self, site_id: str, user_id: str) -> str | None:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            signs = await signs_of(connection, site_id)
            if signs is None or _question(signs) is None or await answered(connection, signs.name):
                return None
            return await keep_as_site(connection, signs, actor=Actor.user(user_id))

    async def put_back(self, payload: str) -> bool:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return await put_back(connection, payload)
