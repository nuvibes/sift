# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking files off a Site: one decision a Site, and its Undo.

The one door for a press on several files. Each filing goes in the write that keeps it as it stood,
so a stop between two pages leaves every file on a receipt with its way back.
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.access import ObjectType, Repository, Viewer
from sift.kernel.access.catalog import (
    files_still_here_on,
    forget_kept_on,
    keep_for_undo_on,
    kept_for_undo_on,
)
from sift.kernel.access.sentences_pieces import files as files_said
from sift.kernel.access.stamps import restricted_for
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_taken, telling
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import extend_receipt
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import OFF_SITES_QUEUE, Subject
from sift.kernel.wiring import Part
from sift.kernel.workbench import (
    ASSET,
    DOER,
    Named,
    Piece,
    Preview,
    Recorded,
    Recorder,
    Reversal,
    Worded,
    payload_held,
)
from sift.slices.people.service_files import _in_paced_pages

log = get_logger(__name__)

#: The pictures of files a decision draws.
PREVIEW = 4

_TAKE_OFF = (
    "DELETE FROM asset_usernames WHERE asset_id IN (SELECT value FROM json_each(?))"
    " AND username_id IN (SELECT id FROM usernames WHERE site_id = ?)"
    " RETURNING asset_id, username_id, source, decided_at, post_id, box_id"
)
_KNOWN = "SELECT 1 FROM sites WHERE id = ?"
#: A receipt nobody has taken back: what it holds, and how many rows it keeps for its Undo.
_STANDING = (
    "SELECT d.payload AS payload,"
    " (SELECT COUNT(*) FROM undo_rows u WHERE u.receipt_id = d.id) AS kept"
    " FROM workbench_decisions d WHERE d.id = ? AND d.queue = ? AND d.reversed_at IS NULL"
)
#: Each filing under the username it was under, while that username is still the Site's.
_PUT_BACK = (
    "INSERT OR IGNORE INTO asset_usernames"
    " (asset_id, username_id, source, decided_at, post_id, box_id)"
    " SELECT json_extract(k.value, '$.asset'), u.id, json_extract(k.value, '$.row[0]'),"
    " json_extract(k.value, '$.row[1]'), json_extract(k.value, '$.row[2]'),"
    " json_extract(k.value, '$.row[3]')"
    " FROM json_each(?) AS k JOIN usernames u ON u.id = json_extract(k.value, '$.row[4]')"
    " WHERE u.site_id = ? RETURNING asset_id"
)
#: An Undo pressed after the Site was deleted: nothing went wrong, and nothing can go back.
GONE_SAID = "The Site was deleted after this change, so Sift has no Site to put the files back on."


@dataclass(slots=True)
class OffSite:
    """What one press did on one Site: the files that came off it, and the receipt that puts them
    back."""

    files: list[str] = field(default_factory=list)
    decision_id: str = ""


@dataclass(slots=True)
class _Press:
    """One Site's half of a press, and what its receipt holds so far. `longer`: these are some of
    the press's files, so the title counts none."""

    viewer: Viewer
    site_id: str
    name: str
    unnamed: Collection[str]
    longer: bool
    receipt: str = ""
    kept: int = 0
    shown: list[str] = field(default_factory=list)


class OffSites:
    """Takes files off a Site, and is the reverser of the receipts that writes."""

    name = OFF_SITES_QUEUE
    reversible = True

    def __init__(
        self,
        database: Database,
        access: Repository,
        *,
        recorder: Recorder,
        touched: Callable[[Sequence[str]], Awaitable[None]],
    ) -> None:
        self._db = database
        self._access = access
        self._recorder = recorder
        self._touched = touched

    async def take_off(
        self,
        viewer: Viewer,
        site_id: str,
        name: str,
        asset_ids: Sequence[str],
        *,
        unnamed: Collection[str] = (),
        longer: bool = False,
        receipt: str = "",
    ) -> OffSite:
        """Take these files off one Site, touching no file on disk; one that was not on it is left
        alone. `unnamed` is the files in the viewer's own Hidden, which the receipt counts instead.
        A page of a `longer` press hands back the `receipt` the page before it answered. The caller
        tells the word index."""
        press = _Press(viewer, site_id, name, unnamed, longer)
        row = await self._db.fetch_one(_STANDING, (receipt, OFF_SITES_QUEUE)) if receipt else None
        if row is not None:
            press.receipt, press.kept = receipt, int(row["kept"])
            press.shown = [str(one) for one in payload_held(str(row["payload"]))["files"]]
        done = OffSite(decision_id=press.receipt)

        async def write_page(page: list[str]) -> float:
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                began = time.monotonic()
                off = await self._off_on(connection, press, page)
                if off:
                    announce_taken(EVERY_ADMIN)
            done.files += off
            done.decision_id = press.receipt
            return (time.monotonic() - began) * 1000

        await _in_paced_pages(list(dict.fromkeys(asset_ids)), write_page)
        log.info("people.off_site", site_id=site_id, files=len(done.files))
        return done

    async def _off_on(
        self, connection: Connection, press: _Press, page: Sequence[str]
    ) -> list[str]:
        """The filings of one page gone, every row as it stood kept for the receipt; the files."""
        kept = [
            {
                "table": "asset_usernames",
                "asset": row["asset_id"],
                "row": [
                    row[each]
                    for each in ("source", "decided_at", "post_id", "box_id", "username_id")
                ],
            }
            for row in await connection.execute_fetchall(
                _TAKE_OFF, (json.dumps(list(page)), press.site_id)
            )
        ]
        gone = {str(one["asset"]) for one in kept}
        files = [one for one in page if one in gone]
        if files:
            await self._record_on(connection, press, files, kept)
        return files

    async def _record_on(
        self,
        connection: Connection,
        press: _Press,
        files: Sequence[str],
        kept: Sequence[Mapping[str, object]],
    ) -> None:
        """The receipt, begun by the first page and extended by each after; one taken back since is
        left, and another begun."""
        subjects = [Subject(kind="asset", id=one) for one in files]
        shown = [*press.shown, *files][:PREVIEW]
        if press.receipt:
            title = await self._title(press, press.kept + len(files), "")
            if await extend_receipt(
                connection,
                press.receipt,
                title=title,
                payload=json.dumps({"site_id": press.site_id, "files": shown}),
                subjects=subjects,
            ):
                await keep_for_undo_on(connection, press.receipt, kept, after=press.kept)
                press.kept, press.shown = press.kept + len(kept), shown
                return
            shown = list(files[:PREVIEW])
        press.receipt = await self._recorder.record_on(
            connection,
            queue=OFF_SITES_QUEUE,
            user_id=press.viewer.id,
            title=await self._title(press, len(files), files[0]),
            detail="".join(_undo_said(press.name, len(files))),
            payload=json.dumps({"site_id": press.site_id, "files": shown}),
            subjects=[Subject(kind="site", id=press.site_id, name=press.name), *subjects],
        )
        await keep_for_undo_on(connection, press.receipt, kept)
        press.kept, press.shown = len(kept), shown

    async def _title(self, press: _Press, files: int, only: str) -> str:
        """A receipt's stored title; its line is worded from what it recorded (`worded`)."""
        where = files_said(files)
        if press.longer:
            # A title that changes moves the line to another press.
            where = "the selected files"
        elif files == 1 and only not in press.unnamed:
            where = (await names_for_assets(self._db, [only])).get(only) or where
        return f"You removed {where} from the Site {press.name}"

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """The files that came off, the first few this viewer may still be shown."""
        files = [str(one) for one in payload_held(payload).get("files") or []][:PREVIEW]
        seen = await self._access.standing_of(viewer, files)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}")
            for one in files
            if one in seen and (viewer.show_hidden or not seen[one])
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        """Put every filing back as it stood. One made again since is left as it is, and one whose
        username has gone stays off. True if anything moved."""
        site_id = str(payload_held(payload).get("site_id") or "")
        if await self._access.visible_site(viewer, site_id) is None:
            # A Site this reader may not see is not told apart from one that is there.
            if await self._db.fetch_one(_KNOWN, (site_id,)) is None:
                return Reversal(put_back=0, of=1, said=GONE_SAID)
            return False
        async with self._db.read() as connection:
            kept = await kept_for_undo_on(connection, receipt_id)
        of_file: dict[str, list[dict[str, object]]] = {}
        for one in kept:
            of_file.setdefault(str(one["asset"]), []).append(one)
        back: list[str] = []

        async def write_page(page: list[str]) -> float:
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                began = time.monotonic()
                here = await files_still_here_on(connection, page)
                rows = [one for asset_id in page if asset_id in here for one in of_file[asset_id]]
                landed = await connection.execute_fetchall(_PUT_BACK, (json.dumps(rows), site_id))
                back.extend(str(row["asset_id"]) for row in landed)
                if told := await restricted_for(connection, ObjectType.SITE, site_id):
                    announce_taken(told)
            return (time.monotonic() - began) * 1000

        await _in_paced_pages(list(of_file), write_page)
        if not back:
            return False
        async with self._db.write() as connection:
            await forget_kept_on(connection, receipt_id)
        await self._touched(list(dict.fromkeys(back)))
        return True

    def worded(self, recorded: Recorded) -> Worded | None:
        """The line as it reads now: the one file by its name or how many, and the Site."""
        files = [one for one in recorded.subjects if one.kind == "asset"]
        site = next((one for one in recorded.subjects if one.kind == "site"), None)
        if site is None or not files:
            return None
        where: Piece = (
            Named(kind="asset", id=files[0].id, recorded=files[0].name)
            if len(files) == 1
            else files_said(len(files))
        )
        named = Named(kind="site", id=site.id, recorded=site.name)
        return Worded(
            said=(DOER, " removed ", where, " from the Site ", named),
            more=_undo_said(named, len(files)),
        )


def _undo_said[Name](name: Name, files: int) -> tuple[Name | str, ...]:
    """What the Undo of it puts back."""
    file = "the file" if files == 1 else "the files"
    kept = " again. No file is touched and nothing is deleted."
    return (f"Undo puts {file} on the Site ", name, kept)


OFF_SITES: Part[OffSites] = Part("people_off_sites")
