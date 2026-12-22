# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files a page's runs failed on, read for one viewer: a file hidden from them is left out of
the list and of the count, and one deleted since is named with nowhere to go."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.access import Repository, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history_events import LedgerEvent, subjects_present
from sift.kernel.db import Database


async def failures_among(
    database: Database,
    access: Repository | None,
    viewer: Viewer,
    found: Sequence[LedgerEvent],
    reported: Mapping[str, Mapping[str, int]],
) -> dict[str, say.Failures]:
    """Each "ran" line's failures by its event's id. A run from before they were kept says the
    reasons its own record holds (`reported`), with no file under them."""
    ran = {one.id: say.payload_of(one.payload) for one in found if one.verb == "ran"}
    kept = {key: say.failures_in(payload) for key, payload in ran.items()}
    ids = [one for _total, rows in kept.values() for row in rows for one, _name in _files(row)]
    there = {key for _kind, key in await subjects_present(database, {"asset": ids})}
    seen = await access.visible_of(viewer, sorted(there)) if access is not None and there else set()
    answered: dict[str, say.Failures] = {}
    for event in found:
        if event.id not in ran:
            continue
        total, rows = kept[event.id]
        if total is None:
            why = next((reported[one.id] for one in event.subjects if one.id in reported), {})
            # Tries that were tried again are in the older count, and reasons a finished job noted
            # are in the record: the smaller of the two is what the reasons account for.
            failed = int(str(ran[event.id].get("jobs_failed") or 0))
            failed = min(failed, sum(why.values())) if why else failed
            answered[event.id] = say.Failures(
                failed, tuple(say.Failure(words, times=n) for words, n in why.items())
            )
            continue
        each: list[say.Failure] = []
        for row in rows:
            files = _files(row)
            shown = [one for one in files if one[0] in seen or one[0] not in there]
            unseen = len(files) - len(shown)
            total -= unseen
            n = int(str(row.get("n") or 0)) - unseen
            if n > 0:
                pieces = tuple(_piece(key, name, gone=key not in there) for key, name in shown)
                each.append(
                    say.Failure(
                        str(row.get("why") or ""),
                        files=pieces,
                        of_files=n if files else 0,
                        times=0 if files else n,
                    )
                )
        answered[event.id] = say.Failures(total, tuple(each))
    return answered


def _files(row: Mapping[str, object]) -> list[tuple[str, str | None]]:
    listed = row.get("files")
    if not isinstance(listed, list):
        return []
    return [(str(one[0]), one[1]) for one in listed if isinstance(one, list) and len(one) == 2]


def _piece(asset_id: str, name: str | None, *, gone: bool) -> say.Piece:
    if gone:
        return say.Piece(say.since_deleted(name) if name else say.A_GONE["asset"])
    return say.thing("asset", asset_id, name or say.A_THING["asset"])
