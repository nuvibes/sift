# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from sift.kernel.access.merging import staying
from sift.kernel.content import FolderNode, TreeReads
from sift.kernel.db import Connection, Database, IntegrityError, Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice


@dataclass(frozen=True, slots=True)
class Claim:
    id: str
    folder_id: str
    kind: str
    name_key: str
    proposed: str
    person_id: str | None
    group_id: str | None
    site: str | None
    is_username: bool
    evidence: str
    state: str
    created_at: int


@dataclass(frozen=True, slots=True)
class NameFiling:
    asset_id: str
    source: str
    decided_at: int | None
    post_id: str | None


def claim_from_row(row: Row) -> Claim:
    return Claim(
        id=str(row["id"]),
        folder_id=str(row["folder_id"]),
        kind=str(row["kind"]),
        name_key=str(row["name_key"]),
        proposed=str(row["proposed"]),
        person_id=None if row["person_id"] is None else str(row["person_id"]),
        group_id=None if row["group_id"] is None else str(row["group_id"]),
        site=None if row["site"] is None else str(row["site"]),
        is_username=bool(row["is_username"]),
        evidence=str(row["evidence"]),
        state=str(row["state"]),
        created_at=int(row["created_at"]),
    )


_SITE_NAMES = splice("SELECT s.name FROM sites s WHERE {{STAYS}}", STAYS=staying("'site'", "s.id"))
_SITE_OF_USERNAME = "SELECT site_id FROM usernames WHERE id = ?"
_SITE_NAMED = "SELECT id FROM sites WHERE name = ?"

_PEOPLE_NAMES = splice(
    "SELECT p.id, p.name FROM people p WHERE {{STAYS}}", STAYS=staying("'person'", "p.id")
)

_SIGNATURES = "SELECT folder_id, signature FROM folder_passes"
_WRITE_SIGNATURES = (
    "INSERT INTO folder_passes (folder_id, signature, scanned_at) "
    "SELECT value ->> 0, value ->> 1, ? FROM json_each(?) WHERE true "
    "ON CONFLICT(folder_id) DO UPDATE SET signature = excluded.signature, "
    "scanned_at = excluded.scanned_at"
)

_LAST_READ = "SELECT scanned_at FROM folder_passes WHERE folder_id = ?"

_INSERT_CLAIM = """
INSERT INTO folder_claims
  (id, folder_id, kind, name_key, proposed, person_id, group_id, site, is_username,
   evidence, state, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
ON CONFLICT(folder_id, name_key) DO NOTHING
"""

_RESPELL_PENDING_CLAIM = """
UPDATE folder_claims SET proposed = ?
 WHERE folder_id = ? AND name_key = ? AND state = 'pending' AND proposed <> ?
"""

_CLAIMS_FOR_FOLDER = "SELECT * FROM folder_claims WHERE folder_id = ?"
_CLAIM_BY_ID = "SELECT * FROM folder_claims WHERE id = ?"
_EVERY_PENDING_CLAIM = "SELECT * FROM folder_claims WHERE state = 'pending'"

_LEAVE_NAME_OUT = """
INSERT INTO folder_claims
  (id, folder_id, kind, name_key, proposed, evidence, state, created_at, decided_at)
VALUES (?, ?, 'person', ?, ?, 'filenames', 'rejected', ?, ?)
ON CONFLICT(folder_id, name_key) DO UPDATE
   SET state = 'rejected', decided_at = excluded.decided_at
 WHERE state = 'pending' AND kind = 'person'
"""
_NAMES_LEFT_OUT = (
    "SELECT name_key FROM folder_claims"
    " WHERE folder_id = ? AND kind = 'person' AND +state = 'rejected'"
)
_LET_NAME_IN = (
    "DELETE FROM folder_claims"
    " WHERE folder_id = ? AND name_key = ? AND kind = 'person' AND state = 'rejected'"
)
_RETIRE_CLAIMS = (
    "DELETE FROM folder_claims WHERE state = 'pending' AND id IN (SELECT value FROM json_each(?))"
)
_PENDING_CLAIMS = "SELECT * FROM folder_claims WHERE state = 'pending' ORDER BY id LIMIT ? OFFSET ?"
_SETTLE_CLAIM = "UPDATE folder_claims SET state = ?, decided_at = ? WHERE id = ? AND state = ?"

_REJECT_NAME = (
    "INSERT INTO claim_rejections (name_key, created_at) VALUES (?, ?) "
    "ON CONFLICT(name_key) DO NOTHING"
)
_REJECTED_NAMES = "SELECT name_key FROM claim_rejections"
_FORGET_REJECTION = "DELETE FROM claim_rejections WHERE name_key = ?"

_REOPEN_CLAIM = (
    "UPDATE folder_claims SET state = 'pending', decided_at = NULL"
    " WHERE id = ? AND state != 'pending'"
)

_REMEMBER_FOLDER_PERSON = (
    "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES (?, ?, ?) "
    "ON CONFLICT(folder_id, person_id) DO NOTHING"
)
_PEOPLE_OF_FOLDERS = "SELECT folder_id, person_id FROM folder_people"
_FORGET_FOLDER_PERSON = "DELETE FROM folder_people WHERE folder_id = ? AND person_id = ?"

_REFUSE_FOLDER_PERSON = (
    "INSERT INTO folder_refusals (folder_id, person_id, created_at) SELECT ?, ?, ? "
    "WHERE EXISTS (SELECT 1 FROM people WHERE id = ?) "
    "ON CONFLICT(folder_id, person_id) DO NOTHING"
)
_FOLDER_REFUSALS = "SELECT folder_id, person_id FROM folder_refusals"
_FORGET_FOLDER_REFUSAL = "DELETE FROM folder_refusals WHERE folder_id = ? AND person_id = ?"
_FOLDER_PERSON_STANDS = "SELECT 1 FROM folder_people WHERE folder_id = ? AND person_id = ?"
_FILED_BY_A_FOLDER = (
    "SELECT asset_id FROM asset_people WHERE person_id = ? AND source = ? AND asset_id IN (?*)"
)
_CARRYING_OTHERS = (
    "SELECT DISTINCT o.asset_id AS asset_id FROM asset_people o "
    "WHERE o.person_id <> ? AND o.asset_id IN (?*) "
    "AND NOT EXISTS (SELECT 1 FROM asset_people h "
    "WHERE h.asset_id = o.asset_id AND h.person_id = ?)"
)
_SPELLINGS_OF_PERSON = (
    "SELECT name FROM people WHERE id = :person "
    "UNION SELECT alias FROM people_aliases WHERE person_id = :person"
)
_PERSON_NAME = "SELECT rtrim(name) AS name FROM people WHERE id = ?"

_CONFIRMED_SITE_FOLDERS = (
    "SELECT folder_id FROM folder_claims WHERE kind = 'site' AND state = 'confirmed'"
)


_UNFILE_FILING = (
    "DELETE FROM asset_usernames WHERE username_id = ? AND source = ? AND asset_id IN (?*)"
)

_UNFILE_FROM_A_NAME = (
    "DELETE FROM asset_usernames WHERE username_id = ? AND source IN (?, ?) AND asset_id IN (?*)"
)

_REFUSE_FILENAME = (
    "INSERT INTO filename_refusals (asset_id, created_at) VALUES (?, ?) "
    "ON CONFLICT(asset_id) DO NOTHING"
)
_REFUSED_FILENAMES = "SELECT asset_id FROM filename_refusals"

_FORGET_WAITING_NUMBERS = "DELETE FROM username_numbers_waiting"
_REMEMBER_WAITING_NUMBER = (
    "INSERT INTO username_numbers_waiting (site, number, files, seen_at) VALUES (?, ?, ?, ?)"
)
_WAITING_NUMBERS = "SELECT site, number, files FROM username_numbers_waiting ORDER BY files DESC"
_COUNT_WAITING_NUMBERS = "SELECT COUNT(*) AS total FROM username_numbers_waiting"

# quirk: Older SQLite caps a statement at 999 bound values
_UNFILE_AT_A_TIME = 500

_FILED_FROM_A_NAME_UNDER = (
    "SELECT asset_id, source, decided_at, post_id FROM asset_usernames "
    "WHERE username_id = ? AND source IN (?, ?) ORDER BY asset_id"
)

_REFILE_FROM_A_NAME = (
    "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at, post_id) "
    "VALUES (?, ?, ?, ?, ?) "
    "ON CONFLICT(asset_id, username_id) DO NOTHING"
)

_UNREFUSE_FILENAME = "DELETE FROM filename_refusals WHERE asset_id IN (?*)"


_FILED_WITHOUT_ASKING = """
SELECT fp.folder_id AS folder_id, fp.person_id AS person_id
  FROM folder_people fp
 WHERE NOT EXISTS (SELECT 1 FROM folder_claims c
                    WHERE c.folder_id = fp.folder_id
                      AND c.kind = 'person'
                      AND c.state = 'confirmed')
 -- ordered by the clock: a filing has no id of its own; its key is the folder and the person
 ORDER BY fp.created_at DESC, fp.folder_id ASC
"""


class Store:
    def __init__(self, database: Database) -> None:
        self._db = database
        self._tree = TreeReads(database)

    @property
    def database(self) -> Database:
        return self._db

    @staticmethod
    def _now() -> int:
        return int(time.time())

    async def folders_with_files(self) -> list[FolderNode]:
        return await self._tree.folders_with_files()

    async def assets_under(self, folder_id: str) -> list[str]:
        return await self._tree.assets_under(folder_id)

    async def folders_holding(self, asset_ids: Sequence[str]) -> dict[str, set[str]]:
        return await self._tree.folders_holding(asset_ids)

    async def assets_present_under(self, folder_id: str) -> list[str]:
        return await self._tree.assets_present_under(folder_id)

    async def filenames_in(self, folder_id: str) -> list[str]:
        return await self._tree.filenames_in(folder_id)

    async def filenames_by_folder(self, folder_ids: Sequence[str]) -> dict[str, list[str]]:
        return await self._tree.filenames_by_folder(folder_ids)

    async def files_in(self, folder_id: str) -> list[tuple[str, str]]:
        return await self._tree.files_in(folder_id)

    async def files_in_on(self, connection: Connection, folder_id: str) -> list[tuple[str, str]]:
        return await self._tree.files_in_on(connection, folder_id)

    async def folder_ids(self) -> dict[tuple[str, str], str]:
        return await self._tree.folder_ids()

    async def site_names(self) -> list[str]:
        rows = await self._db.fetch_all(_SITE_NAMES)
        return [str(row["name"]) for row in rows]

    async def sites_of_on(
        self, connection: Connection, *, usernames: Sequence[str] = (), named: Sequence[str] = ()
    ) -> set[str]:
        found: set[str] = set()
        for username_id in usernames:
            for row in await connection.execute_fetchall(_SITE_OF_USERNAME, (username_id,)):
                if row["site_id"] is not None:
                    found.add(str(row["site_id"]))
        for name in named:
            for row in await connection.execute_fetchall(_SITE_NAMED, (name,)):
                found.add(str(row["id"]))
        return found

    async def people_names(self) -> list[tuple[str, str]]:
        rows = await self._db.fetch_all(_PEOPLE_NAMES)
        return [(str(row["id"]), str(row["name"])) for row in rows]

    async def people_names_on(self, connection: Connection) -> list[tuple[str, str]]:
        rows = await (await connection.execute(_PEOPLE_NAMES)).fetchall()
        return [(str(row["id"]), str(row["name"])) for row in rows]

    async def signatures(self) -> dict[str, str]:
        rows = await self._db.fetch_all(_SIGNATURES)
        return {str(row["folder_id"]): str(row["signature"]) for row in rows}

    async def close_pass(
        self, *, retired: Sequence[str], signatures: Sequence[tuple[str, str]], read_at: int
    ) -> int:
        async with self._db.write() as connection:
            cursor = await connection.execute(_RETIRE_CLAIMS, (json.dumps(list(retired)),))
            await connection.execute(
                _WRITE_SIGNATURES, (read_at, json.dumps([list(pair) for pair in signatures]))
            )
            return int(cursor.rowcount or 0)

    async def add_claim(
        self,
        *,
        folder_id: str,
        kind: str,
        name_key: str,
        proposed: str,
        person_id: str | None,
        group_id: str | None,
        site: str | None,
        is_username: bool,
        evidence: str,
    ) -> int:
        async with self._db.write() as connection:
            await connection.execute(
                _RESPELL_PENDING_CLAIM, (proposed, folder_id, name_key, proposed)
            )
            cursor = await connection.execute(
                _INSERT_CLAIM,
                (
                    new_id(),
                    folder_id,
                    kind,
                    name_key,
                    proposed,
                    person_id,
                    group_id,
                    site,
                    1 if is_username else 0,
                    evidence,
                    self._now(),
                ),
            )
            return int(cursor.rowcount or 0)

    async def claims_for(self, folder_id: str) -> list[Claim]:
        rows = await self._db.fetch_all(_CLAIMS_FOR_FOLDER, (folder_id,))
        return [claim_from_row(row) for row in rows]

    async def claim(self, claim_id: str) -> Claim | None:
        row = await self._db.fetch_one(_CLAIM_BY_ID, (claim_id,))
        return None if row is None else claim_from_row(row)

    async def every_pending(self) -> list[Claim]:
        rows = await self._db.fetch_all(_EVERY_PENDING_CLAIM)
        return [claim_from_row(row) for row in rows]

    async def pending(self, *, limit: int, offset: int) -> list[Claim]:
        rows = await self._db.fetch_all(_PENDING_CLAIMS, (limit, offset))
        return [claim_from_row(row) for row in rows]

    async def settle_on(self, connection: Connection, claim_id: str, state: str) -> bool:
        cursor = await connection.execute(_SETTLE_CLAIM, (state, self._now(), claim_id, "pending"))
        return bool(cursor.rowcount)

    async def reopen_on(self, connection: Connection, claim_id: str) -> bool:
        cursor = await connection.execute(_REOPEN_CLAIM, (claim_id,))
        return bool(cursor.rowcount)

    async def leave_names_out_on(
        self, connection: Connection, folder_id: str, names: Mapping[str, str]
    ) -> list[str]:
        now = self._now()
        left_out: list[str] = []
        for name_key, name in names.items():
            cursor = await connection.execute(
                _LEAVE_NAME_OUT, (new_id(), folder_id, name_key, name, now, now)
            )
            if cursor.rowcount:
                left_out.append(name_key)
        return left_out

    async def let_names_in_on(
        self, connection: Connection, names_left_out: Sequence[tuple[str, str]]
    ) -> None:
        await connection.executemany(_LET_NAME_IN, names_left_out)

    async def files_not_read_yet(self, folder_id: str) -> set[str]:
        read = await self._db.fetch_one(_LAST_READ, (folder_id,))
        return await self._tree.files_first_seen_in(
            folder_id, since=0 if read is None else int(read["scanned_at"])
        )

    async def names_left_out(self, folder_id: str) -> set[str]:
        rows = await self._db.fetch_all(_NAMES_LEFT_OUT, (folder_id,))
        return {str(row["name_key"]) for row in rows}

    async def reject_name_on(self, connection: Connection, name_key: str) -> None:
        await connection.execute(_REJECT_NAME, (name_key, self._now()))

    async def forget_rejection_on(self, connection: Connection, name_key: str) -> None:
        await connection.execute(_FORGET_REJECTION, (name_key,))

    async def rejected_names(self) -> set[str]:
        rows = await self._db.fetch_all(_REJECTED_NAMES)
        return {str(row["name_key"]) for row in rows}

    async def remember_folder_person_on(
        self, connection: Connection, *, folder_id: str, person_id: str
    ) -> bool:
        cursor = await connection.execute(
            _REMEMBER_FOLDER_PERSON, (folder_id, person_id, self._now())
        )
        return bool(cursor.rowcount)

    async def refuse_folder_person_on(
        self, connection: Connection, *, folder_id: str, person_id: str
    ) -> bool:
        if await self._tree.said_on(connection, folder_id) is None:
            return False
        cursor = await connection.execute(
            _REFUSE_FOLDER_PERSON, (folder_id, person_id, self._now(), person_id)
        )
        return bool(cursor.rowcount)

    async def forget_folder_refusal_on(
        self, connection: Connection, *, folder_id: str, person_id: str
    ) -> None:
        await connection.execute(_FORGET_FOLDER_REFUSAL, (folder_id, person_id))

    async def folder_person_stands(self, folder_id: str, person_id: str) -> bool:
        return await self._db.fetch_one(_FOLDER_PERSON_STANDS, (folder_id, person_id)) is not None

    async def filed_by_a_folder(
        self, person_id: str, asset_ids: Sequence[str], *, source: str
    ) -> list[str]:
        wanted = list(dict.fromkeys(asset_ids))
        found: list[str] = []
        for at in range(0, len(wanted), _UNFILE_AT_A_TIME):
            query, bound = in_clause(_FILED_BY_A_FOLDER, wanted[at : at + _UNFILE_AT_A_TIME])
            rows = await self._db.fetch_all(query, [person_id, source, *bound])
            found += [str(row["asset_id"]) for row in rows]
        return found

    async def carrying_others(self, person_id: str, asset_ids: Sequence[str]) -> set[str]:
        wanted = list(asset_ids)
        found: set[str] = set()
        for at in range(0, len(wanted), _UNFILE_AT_A_TIME):
            query, bound = in_clause(_CARRYING_OTHERS, wanted[at : at + _UNFILE_AT_A_TIME])
            rows = await self._db.fetch_all(query, [person_id, *bound, person_id])
            found.update(str(row["asset_id"]) for row in rows)
        return found

    async def spellings_of(self, person_id: str) -> list[str]:
        rows = await self._db.fetch_all(_SPELLINGS_OF_PERSON, {"person": person_id})
        return [str(row["name"]) for row in rows]

    async def names_on_the_path(self, folder_id: str) -> list[str]:
        return await self._tree.names_on_the_path(folder_id)

    async def folder_refusals(self) -> set[tuple[str, str]]:
        rows = await self._db.fetch_all(_FOLDER_REFUSALS)
        return {(str(row["folder_id"]), str(row["person_id"])) for row in rows}

    async def person_name_on(self, connection: Connection, person_id: str) -> str:
        row = await (await connection.execute(_PERSON_NAME, (person_id,))).fetchone()
        return "" if row is None else str(row["name"])

    async def folder_said_on(self, connection: Connection, folder_id: str) -> str:
        return await self._tree.said_on(connection, folder_id) or ""

    async def forget_folder_person_on(
        self, connection: Connection, *, folder_id: str, person_id: str
    ) -> bool:
        cursor = await connection.execute(_FORGET_FOLDER_PERSON, (folder_id, person_id))
        return bool(cursor.rowcount)

    async def confirmed_site_folders(self) -> set[str]:
        rows = await self._db.fetch_all(_CONFIRMED_SITE_FOLDERS)
        return {str(row["folder_id"]) for row in rows}

    async def filed_without_asking(self) -> list[tuple[str, str]]:
        rows = await self._db.fetch_all(_FILED_WITHOUT_ASKING)
        return [(str(r["folder_id"]), str(r["person_id"])) for r in rows]

    async def unfile_on(
        self, connection: Connection, *, username_id: str, source: str, asset_ids: Sequence[str]
    ) -> int:
        wanted = list(asset_ids)
        removed = 0
        for at in range(0, len(wanted), _UNFILE_AT_A_TIME):
            page = wanted[at : at + _UNFILE_AT_A_TIME]
            statement, bound = in_clause(_UNFILE_FILING, page)
            cursor = await connection.execute(statement, [username_id, source, *bound])
            removed += int(cursor.rowcount or 0)
        return removed

    async def unfile_from_a_name_on(
        self,
        connection: Connection,
        *,
        username_id: str,
        sources: tuple[str, str],
        asset_ids: Sequence[str],
    ) -> int:
        wanted = list(asset_ids)
        removed = 0
        for at in range(0, len(wanted), _UNFILE_AT_A_TIME):
            page = wanted[at : at + _UNFILE_AT_A_TIME]
            statement, bound = in_clause(_UNFILE_FROM_A_NAME, page)
            cursor = await connection.execute(statement, [username_id, *sources, *bound])
            removed += int(cursor.rowcount or 0)
        return removed

    async def filed_from_a_name_under(
        self, username_id: str, sources: tuple[str, str]
    ) -> list[NameFiling]:
        rows = await self._db.fetch_all(_FILED_FROM_A_NAME_UNDER, (username_id, *sources))
        return [
            NameFiling(
                asset_id=str(row["asset_id"]),
                source=str(row["source"]),
                decided_at=None if row["decided_at"] is None else int(row["decided_at"]),
                post_id=None if row["post_id"] is None else str(row["post_id"]),
            )
            for row in rows
        ]

    async def refile_from_a_name_on(
        self, connection: Connection, username_id: str, filings: Sequence[NameFiling]
    ) -> int:
        written = 0
        for one in filings:
            try:
                cursor = await connection.execute(
                    _REFILE_FROM_A_NAME,
                    (one.asset_id, username_id, one.source, one.decided_at, one.post_id),
                )
            except IntegrityError:
                continue
            written += int(cursor.rowcount or 0)
        return written

    async def unrefuse_filename_on(self, connection: Connection, asset_ids: Sequence[str]) -> None:
        wanted = list(asset_ids)
        for at in range(0, len(wanted), _UNFILE_AT_A_TIME):
            statement, bound = in_clause(_UNREFUSE_FILENAME, wanted[at : at + _UNFILE_AT_A_TIME])
            await connection.execute(statement, bound)

    async def refuse_filename_on(self, connection: Connection, asset_ids: Sequence[str]) -> None:
        now = self._now()
        await connection.executemany(_REFUSE_FILENAME, [(one, now) for one in asset_ids])

    async def refused_filenames(self) -> set[str]:
        rows = await self._db.fetch_all(_REFUSED_FILENAMES)
        return {str(row["asset_id"]) for row in rows}

    async def remember_waiting_numbers(self, waiting: Sequence[tuple[str, str, int]]) -> None:
        async with self.write() as connection:
            await connection.execute(_FORGET_WAITING_NUMBERS)
            if waiting:
                now = self._now()
                await connection.executemany(
                    _REMEMBER_WAITING_NUMBER,
                    [(site, number, files, now) for site, number, files in waiting],
                )

    async def waiting_numbers(self) -> list[tuple[str, str, int]]:
        rows = await self._db.fetch_all(_WAITING_NUMBERS)
        return [(str(row["site"]), str(row["number"]), int(row["files"])) for row in rows]

    async def count_waiting_numbers(self) -> int:
        row = await self._db.fetch_one(_COUNT_WAITING_NUMBERS)
        return 0 if row is None else int(row["total"])

    async def folder_people(self) -> dict[str, set[str]]:
        rows = await self._db.fetch_all(_PEOPLE_OF_FOLDERS)
        answered: dict[str, set[str]] = {}
        for row in rows:
            answered.setdefault(str(row["folder_id"]), set()).add(str(row["person_id"]))
        return answered

    def write(self) -> AbstractAsyncContextManager[Connection]:
        return self._db.write()
