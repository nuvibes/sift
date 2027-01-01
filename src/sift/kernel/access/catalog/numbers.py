# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from sift.kernel.access.catalog.made import Made, _clean_username
from sift.kernel.access.catalog.usernames import _SET_USERNAME_NUMBER, _seed_username_on
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.db import Connection, Database, point_read
from sift.kernel.ledger import Actor as LedgerActor
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.ledger import record_event
from sift.kernel.text import clean_token_text
from sift.kernel.vocabulary import VIA_METADATA
from sift.kernel.vocabulary import Subject as LedgerSubject

_SELECT_USERNAME_NAME_BY_NUMBER = point_read(
    "catalog.username_for_number",
    "SELECT a.name AS name, a.number_via AS via,"
    " a.number_agreed AS agreed"
    " FROM usernames a JOIN sites p ON p.id = a.site_id "
    "WHERE p.name = ? AND a.number = ?",
)

_SET_USERNAME_NUMBER_LEARNED = (
    "UPDATE usernames SET number = ?, number_via = ?,"
    " number_agreed = ? WHERE id = ? AND number IS NULL"
)

_SELECT_USERNAME_NUMBER = point_read(
    "catalog.username_number",
    "SELECT number AS number, number_via AS via,"
    " number_agreed AS agreed FROM usernames WHERE id = ?",
)

_SELECT_USERNAME_BY_NAME_ON_SITE = (
    "SELECT a.id AS id, a.number AS number FROM usernames a"
    " JOIN sites p ON p.id = a.site_id WHERE p.name = ? AND a.name = ?"
)


async def set_username_numbers(db: Database, by_username: Mapping[str, str]) -> int:
    filled = 0
    async with db.write() as connection:
        for username_id, number in by_username.items():
            if not username_id or not number:
                continue
            cursor = await connection.execute(_SET_USERNAME_NUMBER, (number, username_id))
            filled += int(cursor.rowcount or 0)
    return filled


NUMBER_TYPED = "typed"

NUMBER_VIAS = (VIA_METADATA, NUMBER_TYPED)


@dataclass(frozen=True, slots=True)
class NumberLearned:
    via: str
    agreed: int | None = None


@dataclass(frozen=True, slots=True)
class NumberedUsername:
    name: str
    via: str | None = None
    agreed: int | None = None


async def username_for_number(db: Database, *, site: str, number: str) -> NumberedUsername | None:
    row = await db.fetch_one(
        _SELECT_USERNAME_NAME_BY_NUMBER, (clean_token_text(site).strip(), number)
    )
    if row is None:
        return None
    return NumberedUsername(
        name=str(row["name"]),
        via=None if row["via"] is None else str(row["via"]),
        agreed=None if row["agreed"] is None else int(row["agreed"]),
    )


@dataclass(frozen=True, slots=True)
class UsernameNumber:
    number: str | None = None
    via: str | None = None
    agreed: int | None = None


async def username_number(db: Database, username_id: str) -> UsernameNumber:
    row = await db.fetch_one(_SELECT_USERNAME_NUMBER, (username_id,))
    if row is None:
        return UsernameNumber()
    return UsernameNumber(
        number=None if row["number"] is None else str(row["number"]),
        via=None if row["via"] is None else str(row["via"]),
        agreed=None if row["agreed"] is None else int(row["agreed"]),
    )


async def remember_username_number(
    db: Database,
    *,
    site: str,
    name: str,
    number: str,
    learned: NumberLearned,
    made: Made,
) -> tuple[str, bool]:
    site = clean_token_text(site).strip()
    async with db.write() as connection:
        known = await (
            await connection.execute(
                _SELECT_USERNAME_BY_NAME_ON_SITE, (site, _clean_username(name))
            )
        ).fetchone()
        if known is not None and known["number"] is not None:
            return str(known["id"]), False
        _, username_id = await _seed_username_on(connection, site=site, name=name, made=made)
        cursor = await connection.execute(
            _SET_USERNAME_NUMBER_LEARNED,
            (number, learned.via, learned.agreed, username_id),
        )
        return username_id, bool(cursor.rowcount)


NumberOutcome = Literal["written", "same", "held", "clash", "missing"]


@dataclass(frozen=True, slots=True)
class NumberTyped:
    outcome: NumberOutcome
    other_id: str | None = None
    other_name: str | None = None


_NUMBER_OF_USERNAME = "SELECT number FROM usernames WHERE id = ?"

_OTHER_USERNAME_WITH_NUMBER = """
SELECT o.id AS id, COALESCE(NULLIF(trim(o.display_name), ''), o.name) AS name
  FROM usernames u JOIN usernames o ON o.site_id = u.site_id AND o.number = ? AND o.id <> u.id
 WHERE u.id = ?
 LIMIT 1
"""

_WRITE_TYPED_USERNAME_NUMBER = (
    "UPDATE usernames SET number = ?, number_via = ?, number_agreed = NULL WHERE id = ?"
)

_USERNAME_FOR_A_LINE = (
    "SELECT u.name AS name, u.person_id AS person_id, rtrim(s.name) AS site"
    " FROM usernames u LEFT JOIN sites s ON s.id = u.site_id WHERE u.id = ?"
)


async def set_username_number(
    db: Database,
    *,
    username_id: str,
    number: str,
    replace: bool = False,
    actor: LedgerActor | None = None,
) -> NumberTyped:
    async with telling(db, whoever_sees("username", username_id), About.LIBRARY) as connection:
        row = await (await connection.execute(_NUMBER_OF_USERNAME, (username_id,))).fetchone()
        if row is None:  # pragma: no cover
            return NumberTyped("missing")
        held = row["number"]
        if held == number:
            return NumberTyped("same")
        if held is not None and not replace:
            return NumberTyped("held")
        other = await (
            await connection.execute(_OTHER_USERNAME_WITH_NUMBER, (number, username_id))
        ).fetchone()
        if other is not None:
            return NumberTyped("clash", other_id=str(other["id"]), other_name=str(other["name"]))
        await connection.execute(_WRITE_TYPED_USERNAME_NUMBER, (number, NUMBER_TYPED, username_id))
        if actor is not None:
            await _say_number_written(connection, actor, username_id, was=held, now=number)
        return NumberTyped("written")


async def _say_number_written(
    connection: Connection, actor: LedgerActor, username_id: str, *, was: object, now: str
) -> None:
    about = await (await connection.execute(_USERNAME_FOR_A_LINE, (username_id,))).fetchone()
    if about is None:  # pragma: no cover
        return
    person = about["person_id"]
    await record_event(
        connection,
        actor=actor,
        verb="edited",
        subject=LedgerSubject(kind="username", id=username_id, name=str(about["name"])),
        object=None if person is None else LedgerObject(kind="person", id=str(person)),
        payload=json.dumps(
            {
                "fields": ["number"],
                "number_site": about["site"],
                "number_before": was,
                "number_after": now,
            }
        ),
    )
