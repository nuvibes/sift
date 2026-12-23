# SPDX-License-Identifier: AGPL-3.0-or-later
"""Take back folder-given names that a folder named for somebody else gave, from the console.

Run with Sift closed (it refuses a library open in a running Sift), on one library's data folder:

    python -m sift.wiring.folder_names --data-dir <folder>            (says what it would do)
    python -m sift.wiring.folder_names --data-dir <folder> --apply    (does it)

`--apply` needs a backup of the library finished in the last hour, or `--i-have-a-backup`.
Each folder taken back gets one line on History, with an Undo, under the admin running it.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from sift.kernel.config import get_settings
from sift.kernel.db import Database, check_sqlite_capabilities
from sift.kernel.db_library import held_open, library_database
from sift.kernel.db_schema import registered_components
from sift.kernel.jobs import JobQueue, JobState
from sift.slices import faces, workbench
from sift.slices.backup import BACKUP_RUN
from sift.slices.suggestions.misfiled import FolderToPutRight, MisfiledNames
from sift.slices.suggestions.store import Store

#: How recent a finished backup must be for `--apply` to go ahead without the flag.
BACKUP_WITHIN_SECONDS = 3600

_ADMINS = "SELECT id, username FROM users WHERE role = 'admin' ORDER BY id"
_VERSIONS = "SELECT component, version FROM schema_version"


class Refused(Exception):
    """Something the operator can put right before running again."""


async def admin_running(database: Database, username: str | None) -> str:
    """The admin the History lines are written under: the only one, or the one named."""
    admins = [(str(row["id"]), str(row["username"])) for row in await database.fetch_all(_ADMINS)]
    if username is not None:
        for user_id, name in admins:
            if name == username:
                return user_id
        raise Refused(f"There's no admin called {username!r}.")
    if len(admins) != 1:
        names = ", ".join(name for _, name in admins) or "none"
        raise Refused(f"Add --username, the admin to write History as. The admins are: {names}.")
    return admins[0][0]


async def schema_current(database: Database) -> None:
    """Refuse a library this version of Sift has not opened yet: its tables may differ."""
    on_disk = {
        str(row["component"]): int(row["version"]) for row in await database.fetch_all(_VERSIONS)
    }
    for name, component in registered_components().items():
        if on_disk.get(name) != component.version:
            raise Refused(
                "open this library in this version of Sift once, close it, then run again"
            )


async def backed_up(database: Database, *, now: float) -> bool:
    """Whether a backup of this library finished in the last hour."""
    runs = await JobQueue(database).newest_of(BACKUP_RUN, limit=10)
    return any(
        run.state is JobState.DONE and now - run.updated_at <= BACKUP_WITHIN_SECONDS for run in runs
    )


def said(planned: Sequence[FolderToPutRight]) -> list[str]:
    """The plan as lines: each folder with something to do, its totals, then the folders where
    every such name is kept."""
    acting = [one for one in planned if one.acts]
    quiet = [one for one in planned if not one.acts]
    lines = ["remove  face-on-file  face-in-archive  right-copy  answer  folder -> person"]
    for one in acting:
        flags = ("standing" if one.standing else "-") + (" gone" if one.folder_id is None else "")
        flags += " resuming" if one.resuming else ""
        lines.append(
            f"{len(one.remove):6}  {one.face_on_file:12}  {one.face_in_archive:15}"
            f"  {one.kept_elsewhere:10}  {flags}  {one.shown} -> {one.person}"
        )
    lines.append(
        f"Folders: {len(acting)}. Names to remove: {sum(len(one.remove) for one in acting)}."
        f" Sift keeps {sum(one.face_on_file for one in acting)} for a face on the file,"
        f" {sum(one.face_in_archive for one in acting)} for a face in the archive and"
        f" {sum(one.kept_elsewhere for one in acting)} for a right copy."
        f" Standing answers to drop: {sum(one.standing for one in acting)}."
    )
    if quiet:
        lines.append(
            f"{len(quiet)} more folders hold such names and keep every one."
            f" Sift keeps {sum(one.face_on_file for one in quiet)} for a face on the file,"
            f" {sum(one.face_in_archive for one in quiet)} for a face in the archive and"
            f" {sum(one.kept_elsewhere for one in quiet)} for a right copy."
        )
    return lines


async def run(
    database: Database,
    *,
    apply: bool,
    have_a_backup: bool,
    username: str | None,
    say: Callable[[str], None],
    data_dir: Path,
    clock: Callable[[], float] = time.time,
) -> int:
    """Plan, say it, and with `apply` do it; how many names were removed."""
    await schema_current(database)
    user_id = await admin_running(database, username)
    proposals = faces.Store(database, data_dir=data_dir)
    misfiled = MisfiledNames(
        Store(database),
        proposals=_Proposals(proposals),
        recorder=workbench.Store(database),
        user_id=user_id,
    )
    planned = await misfiled.plan()
    for line in said(planned):
        say(line)
    if not apply:
        say("Nothing changed. Run again with --apply to remove these names.")
        return 0
    if not have_a_backup and not await backed_up(database, now=clock()):
        raise Refused(
            "No backup finished in the last hour. Press Back up now, or add --i-have-a-backup."
        )
    began = clock()
    done = await misfiled.put_right(planned, said=say)
    say(
        f"Done: {done.removed} names removed from {done.folders} folders in"
        f" {clock() - began:.1f} s. The longest write held {done.longest_hold_ms:.0f} ms."
    )
    return done.removed


class _Proposals:
    """The face side's may-be cards for a folder, as `MisfiledNames` takes them back."""

    def __init__(self, store: faces.Store) -> None:
        self._store = store

    async def withdraw_proposals(self, folder_id: str, person_id: str) -> int:
        return await self._store.withdraw_pile_proposals(folder_id, person_id)


def _print(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


async def _main(arguments: argparse.Namespace) -> None:
    check_sqlite_capabilities(announce=False)
    data_dir = Path(arguments.data_dir) if arguments.data_dir else get_settings().data_dir
    if held_open(library_database(data_dir)):
        raise Refused("this library is open in a running Sift: close Sift, then run again")
    database = Database.for_data_dir(data_dir)
    await database.connect()
    try:
        await run(
            database,
            apply=arguments.apply,
            have_a_backup=arguments.i_have_a_backup,
            username=arguments.username,
            say=_print,
            data_dir=data_dir,
        )
    finally:
        await database.close()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m sift.wiring.folder_names",
        description="Take back names a folder named for somebody else gave its files.",
    )
    parser.add_argument("--data-dir", help="the library's data folder (default: Sift's own)")
    parser.add_argument("--username", help="the admin to write History as, if there are several")
    parser.add_argument("--apply", action="store_true", help="remove the names")
    parser.add_argument(
        "--i-have-a-backup",
        action="store_true",
        help="go ahead without a backup from the last hour",
    )
    arguments = parser.parse_args(argv)
    try:
        asyncio.run(_main(arguments))
    except Refused as refused:
        raise SystemExit(f"\n{refused}\n") from None


if __name__ == "__main__":
    main()
