# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks every page that pages its own presses' files answers to, over HTTP as a signed-in
guest: only their own files and their own total, a page at a time; never a file in their Hidden;
404 for a page they may not open and for a press done with another page."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import cast

from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Object, record_press
from sift.kernel.vocabulary import SubjectKind
from sift.testing.writes import some_files

#: More than two pages of files, the guest seeing all but the last ten.
FILES = 260
SEEN = 249
#: The files of the press on the page the guest is not given, every one in their sight.
ELSEWHERE = 5
_SEES = (
    "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)"
    " ON CONFLICT (user_id, asset_id) DO UPDATE SET concealed = excluded.concealed"
)


def _on(db_path: Path, work):  # type: ignore[no-untyped-def]
    async def go() -> object:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            return await work(database)
        finally:
            await database.close()

    return asyncio.run(go())


_PRESS_OF = (
    "SELECT id FROM workbench_decisions WHERE object_id = ? AND touched IS NOT NULL"
    " ORDER BY decided_at DESC LIMIT 1"
)
_UNSEEN = "DELETE FROM viewer_assets WHERE user_id = ? AND asset_id = ?"
_COUNTED = (
    "INSERT INTO viewer_entity_counts (user_id, kind, object_id, permitted, concealed)"
    " VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id, kind, object_id) DO UPDATE"
    " SET permitted = excluded.permitted, concealed = excluded.concealed"
)


def _files(db_path: Path, admin: str) -> list[str]:
    """`FILES` files then `ELSEWHERE` more, every one in the admin's sight."""

    async def work(database: Database) -> list[str]:
        files = sorted(await some_files(database, FILES)) + await some_files(database, ELSEWHERE)
        async with database.write() as connection:
            await connection.executemany(_SEES, [(admin, one, 0) for one in files])
        return files

    return cast("list[str]", _on(db_path, work))


def _recorded(db_path: Path, admin: str, kind: str, page: str, files: list[str]) -> str:
    """A press on `page` written straight to the record, for a page with no writer of its own here."""

    async def work(database: Database) -> str:
        async with database.write() as connection:
            return await record_press(
                connection,
                actor=Actor.user(admin),
                verb="linked",
                files=files,
                object=Object(kind=cast("SubjectKind", kind), id=page, name="Here"),
            )

    return cast("str", _on(db_path, work))


def _press_of(db_path: Path, page: str) -> str:
    async def work(database: Database) -> str:
        row = await database.fetch_one(_PRESS_OF, (page,))
        assert row is not None, "the press wrote no act"
        return str(row["id"])

    return cast("str", _on(db_path, work))


def _guest_sees(db_path: Path, guest: str, kind: str, page: str, files: list[str]) -> None:
    """`SEEN` files in the guest's sight, one in their Hidden, the rest never theirs, and the page
    counted for them as the visibility fold counts it, so they may open it."""

    async def work(database: Database) -> None:
        async with database.write() as connection:
            seen = files[:SEEN] + files[FILES:]
            await connection.executemany(_SEES, [(guest, one, 0) for one in seen])
            await connection.execute(_SEES, (guest, files[SEEN], 1))
            await connection.executemany(_UNSEEN, [(guest, one) for one in files[SEEN + 1 : FILES]])
            await connection.execute(_COUNTED, (guest, kind, page, SEEN, 1))

    _on(db_path, work)


def guest_pages_only_their_own_files(
    client: TestClient,
    db_path: Path,
    sign_in: Callable[..., str],
    *,
    route: str,
    kind: str,
    shared: str,
    unshared: str,
    add: Callable[[str, list[str]], None] | None = None,
) -> None:
    """`route` is the page's address with no id (`/api/collections`); `shared` is a page the guest
    is given, `unshared` one they are not; `add` puts files on a page through its own writer, which
    records the press. Signed in as an admin on entry."""
    guest = sign_in(client, "guest")
    admin = sign_in(client)
    files = _files(db_path, admin)
    if add is not None:
        add(shared, files[:FILES])
        add(unshared, files[FILES:])
        press, other = _press_of(db_path, shared), _press_of(db_path, unshared)
    else:
        press = _recorded(db_path, admin, kind, shared, files[:FILES])
        other = _recorded(db_path, admin, kind, unshared, files[FILES:])
    body = {"object_type": kind, "object_id": shared, "subject_user_id": guest, "effect": "share"}
    assert client.put("/api/sharing", json=body).status_code == 200
    _guest_sees(db_path, guest, kind, shared, files)

    sign_in(client, "guest")
    opened = client.get(f"{route}/{shared}")
    assert opened.status_code == 200, opened.text
    listed: list[str] = []
    for offset in (0, 100, 200):
        answer = client.get(f"{route}/{shared}/history/{press}/files", params={"offset": offset})
        assert answer.status_code == 200, answer.text
        page = answer.json()
        assert page["total"] == SEEN and page["offset"] == offset
        listed += [one["id"] for one in page["items"]]
    assert len(listed) == SEEN and set(listed) == set(files[:SEEN])
    # The file in their Hidden and the files never theirs are in no page of theirs.
    assert not set(listed) & set(files[SEEN:])

    # A page they may not open, and a press done with another page, are nothing to them.
    assert client.get(f"{route}/{unshared}/history/{other}/files").status_code == 404
    assert client.get(f"{route}/{shared}/history/{other}/files").status_code == 404
