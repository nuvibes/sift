# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace

from sift.kernel.access import Repository, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history_events import (
    LedgerEvent,
    latest_events_of_entities,
    subjects_present,
)
from sift.kernel.access.history_names import names_now
from sift.kernel.access.sentences_lines import RunListed
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.jobs.ledger_report import RunTold

_CAN_HIDE = (
    "SELECT 1 FROM users u WHERE u.id = :viewer AND (u.pin_hash IS NOT NULL OR EXISTS"
    " (SELECT 1 FROM viewer_assets v WHERE v.user_id = u.id AND v.concealed = 1))"
)


async def files_among(
    database: Database,
    access: Repository | None,
    viewer: Viewer,
    found: Sequence[LedgerEvent],
    reported: Mapping[str, Mapping[str, int]],
) -> dict[str, say.RunFiles]:
    ran = {one.id: say.payload_of(one.payload) for one in found if one.verb == "ran"}
    if not viewer.show_hidden:
        viewer = replace(viewer, concealment=Concealment.FULLY_GONE)
    counts = any(one.get("files") or one.get("jobs_failed") for one in ran.values())
    shut = counts and not viewer.show_hidden and await _can_hide(database, viewer)
    only = {key: one for key, payload in ran.items() if (one := _only(payload)) is not None}
    rows = [row for payload in ran.values() for row in say.failures_in(payload)[1]]
    ids = [one.id for row in rows for one in _files(row)]
    ids += [one.id for one in only.values()]
    done = {key: _done(payload) for key, payload in ran.items()}
    finished = {one for each in done.values() for one in (*each.new, *each.files)}
    ids += finished
    there = {key for _kind, key in await subjects_present(database, {"asset": ids})}
    asked = sorted(there | finished)
    seen = await access.visible_of(viewer, asked) if access is not None and asked else set()
    called = await names_now(database, {"asset": sorted(finished & seen)})
    reader = _Reader(viewer, seen, there, shut)
    answered = {
        event.id: _failed(event, ran[event.id], reported, reader)
        for event in found
        if event.id in ran
    }
    about = {key: reader.piece(one) for key, one in only.items() if reader.told_of(one)}
    return {
        key: RunListed(
            failed,
            about.get(key),
            new=_listed(done[key].new, seen, called),
            files=_listed(done[key].files, seen, called),
            more_new=done[key].more_new,
            more_files=done[key].more_files,
            gone=0 if key in only else _gone(done[key], reader),
            counted=(
                None
                if key in about or not shut
                else _counted(ran[key], done[key], key in only, reader)
            ),
        )
        for key, failed in answered.items()
    }


async def told_of_run(
    database: Database, access: Repository | None, viewer: Viewer, run_id: str
) -> RunTold | None:
    if viewer.show_hidden or not await _can_hide(database, viewer):
        return None
    event = (await latest_events_of_entities(database, viewer, "run", [run_id])).get(run_id)
    if event is None:
        return RunTold()
    line = (await files_among(database, access, viewer, [event], {}))[event.id]
    counted = line.counted if isinstance(line, RunListed) else None
    failed = line.failed.each if line.failed is not None else ()
    return RunTold(
        files=_whole((say.payload_of(event.payload) if counted is None else counted).get("files")),
        failed={one.why: one.of_files or one.times for one in failed},
    )


@dataclass(frozen=True)
class _Reader:
    viewer: Viewer
    seen: Set[str]
    there: Set[str]
    shut: bool

    def told_of(self, one: _Kept) -> bool:
        return one.id in self.seen or (one.id not in self.there and one.sayable_gone(self.viewer))

    def piece(self, one: _Kept) -> say.Piece:
        return _piece(one.id, one.name, gone=one.id not in self.there)


def _failed(
    event: LedgerEvent,
    payload: Mapping[str, object],
    reported: Mapping[str, Mapping[str, int]],
    reader: _Reader,
) -> say.Failures:
    total, rows = say.failures_in(payload)
    if total is None:
        if reader.shut:
            return say.Failures(0)
        why = next((reported[one.id] for one in event.subjects if one.id in reported), {})
        failed = int(str(payload.get("jobs_failed") or 0))
        failed = min(failed, sum(why.values())) if why else failed
        return say.Failures(failed, tuple(say.Failure(words, times=n) for words, n in why.items()))
    past = _past(payload, rows, total, reader.viewer) if reader.shut else {}
    total -= sum(past.values())
    each: list[say.Failure] = []
    for row in rows:
        why_one, files = str(row.get("why") or ""), _files(row)
        shown = [one for one in files if reader.told_of(one)]
        unseen = len(files) - len(shown)
        total -= unseen
        n = int(str(row.get("n") or 0)) - unseen - (past.get(why_one, 0) if files else 0)
        if n > 0:
            each.append(
                say.Failure(
                    why_one,
                    files=tuple(reader.piece(one) for one in shown),
                    of_files=n if files else 0,
                    times=0 if files else n,
                )
            )
    return say.Failures(total, tuple(each))


async def _can_hide(database: Database, viewer: Viewer) -> bool:
    return bool(await database.fetch_all(_CAN_HIDE, {"viewer": viewer.id}))


def _past(
    payload: Mapping[str, object],
    rows: Sequence[Mapping[str, object]],
    total: int,
    viewer: Viewer,
) -> dict[str, int]:
    kept = payload.get("failed")
    past = kept.get("past") if isinstance(kept, Mapping) else None
    if isinstance(past, Mapping):
        mine = past.get(viewer.id)
        return {str(why): _whole(n) for why, n in mine.items()} if isinstance(mine, dict) else {}
    unlisted = {
        str(row.get("why") or ""): _whole(row.get("n")) - len(files)
        for row in rows
        if (files := _files(row))
    }
    return unlisted | {"": total - sum(_whole(row.get("n")) for row in rows)}


def _counted(
    payload: Mapping[str, object],
    done: _Done,
    one_file: bool,
    reader: _Reader,
) -> dict[str, int]:
    said = [key for key in ("files", "new") if key in payload]
    if one_file or done.hidden is None or _whole(done.hidden.get("unnamed")):
        return dict.fromkeys(said, 0)
    users, again = done.hidden.get("users"), done.hidden.get("again")
    files, new, places = 0, 0, frozenset[int]()
    if isinstance(users, Mapping) and isinstance(mine := users.get(reader.viewer.id), list):
        files, new, places = mine[0], mine[1], frozenset(mine[2])
    for at, one in enumerate((*done.new, *done.files)):
        if one not in reader.seen and (one in reader.there or at in places):
            times = again.get(one) if isinstance(again, Mapping) else None
            n, times_new = times or (1, at < len(done.new))
            files, new = files + n, new + times_new
    less = {"files": files, "new": new}
    return {key: max(0, _whole(payload[key]) - less[key]) for key in said}


def _gone(done: _Done, reader: _Reader) -> int:
    places: frozenset[int] = frozenset()
    if reader.shut:
        if done.hidden is None or _whole(done.hidden.get("unnamed")):
            return 0
        users = done.hidden.get("users")
        mine = users.get(reader.viewer.id) if isinstance(users, Mapping) else None
        places = frozenset(mine[2]) if isinstance(mine, list) else places
    return sum(
        one not in reader.there and at not in places
        for at, one in enumerate((*done.new, *done.files))
    )


def _whole(value: object) -> int:
    return value if isinstance(value, int) else 0


@dataclass(frozen=True)
class _Done:
    new: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    more_new: bool = False
    more_files: bool = False
    hidden: Mapping[str, object] | None = None


def _done(payload: Mapping[str, object]) -> _Done:
    each = payload.get("each")
    if not isinstance(each, Mapping):
        return _Done()
    new, more_new = _ids(each.get("new"))
    files, more_files = _ids(each.get("files"))
    hidden = payload.get("hidden")
    return _Done(new, files, more_new, more_files, hidden if isinstance(hidden, Mapping) else None)


def _ids(part: object) -> tuple[tuple[str, ...], bool]:
    listed = part.get("ids") if isinstance(part, Mapping) else None
    if not isinstance(part, Mapping) or not isinstance(listed, list):
        return (), False
    return tuple(one for one in listed if isinstance(one, str)), part.get("more") is True


def _listed(
    ids: Sequence[str], seen: Set[str], called: Mapping[tuple[str, str], str]
) -> tuple[say.Piece, ...]:
    return tuple(_piece(one, called.get(("asset", one)), gone=False) for one in ids if one in seen)


@dataclass(frozen=True)
class _Kept:
    id: str
    name: str | None
    hidden_for: frozenset[str] | None

    def sayable_gone(self, viewer: Viewer) -> bool:
        if viewer.show_hidden:
            return True
        return self.hidden_for is not None and viewer.id not in self.hidden_for


def _kept(one: object) -> _Kept | None:
    if not isinstance(one, list) or len(one) not in (2, 3):
        return None
    hidden = one[2] if len(one) == 3 else None
    return _Kept(
        str(one[0]),
        None if one[1] is None else str(one[1]),
        frozenset(str(user) for user in hidden) if isinstance(hidden, list) else None,
    )


def _only(payload: Mapping[str, object]) -> _Kept | None:
    return _kept(payload.get("only"))


def _files(row: Mapping[str, object]) -> list[_Kept]:
    listed = row.get("files")
    if not isinstance(listed, list):
        return []
    return [kept for one in listed if (kept := _kept(one)) is not None]


def _piece(asset_id: str, name: str | None, *, gone: bool) -> say.Piece:
    if gone:
        return say.Piece(say.since_deleted(name) if name else say.A_GONE["asset"])
    return say.thing("asset", asset_id, name or say.A_THING["asset"])
