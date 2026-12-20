# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is left of proposing shoots: the step that drops their tables, and the words of old receipts.

The component stays registered because a library records its version: a name missing from the
registry reads as a component this build has never heard of, which is the newer-library refusal.
Every Photo Set a shoot became stays a set; only the proposals still waiting go."""

from __future__ import annotations

from typing import Any

from sift.kernel.access import Viewer
from sift.kernel.db import Connection, register_schema_initializer
from sift.kernel.log import get_logger
from sift.kernel.workbench import DOER, Named, Preview, Recorded, Worded

log = get_logger(__name__)

COMPONENT = "shoots"
VERSION = 2

#: Children before the table they point at, so no drop cascades into another.
_DROPS = (
    "DROP TABLE IF EXISTS shoot_proposal_items",
    "DROP TABLE IF EXISTS shoot_sets",
    "DROP TABLE IF EXISTS shoot_refusals",
    "DROP TABLE IF EXISTS shoot_proposals",
)

#: The pass's job rows, whatever their state, and a pause somebody held on it: no build claims the
#: type, so a queued row would fail and a finished one would be listed under its bare type name.
#: Its runs stay in the work ledger.
_JOB_TYPE = "shoots_look"
_FORGET_JOBS = "DELETE FROM jobs WHERE type = ?"
_FORGET_HOLD = "DELETE FROM job_holds WHERE kind = 'type' AND name = ?"
_WAITING = "SELECT COUNT(*) AS n FROM shoot_proposals"


async def _table_exists(connection: Connection, name: str) -> bool:
    cursor = await connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    )
    found = await cursor.fetchone()
    await cursor.close()
    return found is not None


async def initialize(connection: Connection, on_disk: int) -> None:
    """Nothing on a new library; on one from before, the tables and the pass's jobs go."""
    if on_disk < 1:
        return
    waiting = 0
    if await _table_exists(connection, "shoot_proposals"):
        cursor = await connection.execute(_WAITING)
        row = await cursor.fetchone()
        await cursor.close()
        waiting = int(row["n"]) if row else 0
    for statement in _DROPS:
        await connection.execute(statement)
    jobs = await connection.execute(_FORGET_JOBS, (_JOB_TYPE,))
    await connection.execute(_FORGET_HOLD, (_JOB_TYPE,))
    log.info("shoots.retired", proposals_dropped=waiting, jobs_removed=jobs.rowcount)


register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["jobs"], baseline=1)


class RetiredShoots:
    """Old receipts of agreeing a shoot or naming its photos, still worded; nothing takes them
    back, as the records Undo read went with the tables."""

    name = "shoots"
    reversible = False

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        del viewer, payload
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        del viewer, receipt_id, payload
        return False

    def worded(self, recorded: Recorded) -> Worded | None:
        """Reads old rows: "You created the Photo Set Beach from 12 photos"."""
        held = recorded.held()
        kind = str(held.get("kind") or "")
        subject = str(held.get("photo_set_id") or held.get("person_id") or "")
        assets = held.get("assets")
        if not subject or not isinstance(assets, list) or not assets:
            return None
        photos = "1 photo" if len(assets) == 1 else f"{len(assets):,} photos"
        if kind == "shoot":
            named = Named(kind="photo_set", id=subject, recorded=_called(held), kind_said=True)
            return Worded(said=(DOER, " created ", named, f" from {photos}"))
        if kind == "named":
            person = Named(kind="person", id=subject)
            return Worded(said=(DOER, " named ", person, f" in {photos} of one shoot"))
        return None


def _called(held: dict[str, Any]) -> str | None:
    name = held.get("name")
    return name if isinstance(name, str) and name else None


__all__ = ["COMPONENT", "VERSION", "RetiredShoots", "initialize"]
