# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files a page's runs name, read for one viewer: a file hidden from them is left out of the
list of failures and of the count, and one deleted since is named with nowhere to go unless it was
in their Hidden and Hidden is locked. The one file a run was about is named by the same rule. The
files a run finished are kept by id alone, so one hidden or deleted is neither listed nor counted."""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass

from sift.kernel.access import Repository, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history_events import LedgerEvent, subjects_present
from sift.kernel.access.history_names import names_now
from sift.kernel.access.sentences_lines import RunListed
from sift.kernel.db import Database


async def files_among(
    database: Database,
    access: Repository | None,
    viewer: Viewer,
    found: Sequence[LedgerEvent],
    reported: Mapping[str, Mapping[str, int]],
) -> dict[str, say.RunFiles]:
    """Each "ran" line's failures by its event's id, the one file each run over one file was about
    and the files each other run finished. A run from before failures were kept says the reasons
    its own record holds (`reported`), with no file under them."""
    ran = {one.id: say.payload_of(one.payload) for one in found if one.verb == "ran"}
    kept = {key: say.failures_in(payload) for key, payload in ran.items()}
    only = {key: one for key, payload in ran.items() if (one := _only(payload)) is not None}
    ids = [one.id for _total, rows in kept.values() for row in rows for one in _files(row)]
    ids += [one.id for one in only.values()]
    there = {key for _kind, key in await subjects_present(database, {"asset": ids})}
    done = {key: _done(payload) for key, payload in ran.items()}
    finished = {one for each in done.values() for one in (*each.new, *each.files)}
    asked = sorted(there | finished)
    seen = await access.visible_of(viewer, asked) if access is not None and asked else set()
    called = await names_now(database, {"asset": sorted(finished & seen)})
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
            shown = [
                one
                for one in files
                if one.id in seen or (one.id not in there and one.sayable_gone(viewer))
            ]
            unseen = len(files) - len(shown)
            total -= unseen
            n = int(str(row.get("n") or 0)) - unseen
            if n > 0:
                pieces = tuple(_piece(one.id, one.name, gone=one.id not in there) for one in shown)
                each.append(
                    say.Failure(
                        str(row.get("why") or ""),
                        files=pieces,
                        of_files=n if files else 0,
                        times=0 if files else n,
                    )
                )
        answered[event.id] = say.Failures(total, tuple(each))
    about = {
        key: _piece(one.id, one.name, gone=one.id not in there)
        for key, one in only.items()
        if one.id in seen or (one.id not in there and one.sayable_gone(viewer))
    }
    return {
        key: RunListed(
            failed,
            about.get(key),
            new=_listed(done[key].new, seen, called),
            files=_listed(done[key].files, seen, called),
            more_new=done[key].more_new,
            more_files=done[key].more_files,
        )
        for key, failed in answered.items()
    }


@dataclass(frozen=True)
class _Done:
    """The files a run finished, by id, as `FilesDone.kept` wrote them."""

    new: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    more_new: bool = False
    more_files: bool = False


def _done(payload: Mapping[str, object]) -> _Done:
    """Nothing for a run from before they were kept."""
    each = payload.get("each")
    if not isinstance(each, Mapping):
        return _Done()
    new, more_new = _ids(each.get("new"))
    files, more_files = _ids(each.get("files"))
    return _Done(new, files, more_new, more_files)


def _ids(part: object) -> tuple[tuple[str, ...], bool]:
    listed = part.get("ids") if isinstance(part, Mapping) else None
    if not isinstance(part, Mapping) or not isinstance(listed, list):
        return (), False
    return tuple(one for one in listed if isinstance(one, str)), part.get("more") is True


def _listed(
    ids: Sequence[str], seen: Set[str], called: Mapping[tuple[str, str], str]
) -> tuple[say.Piece, ...]:
    """Those of these files the reader may be told of, by the names they have now."""
    return tuple(_piece(one, called.get(("asset", one)), gone=False) for one in ids if one in seen)


@dataclass(frozen=True)
class _Kept:
    """A file as a run's line kept it: its id, its name then, and whose Hidden it was in."""

    id: str
    name: str | None
    #: None on a line written before this was kept: nobody knows, so it counts as hidden.
    hidden_for: frozenset[str] | None

    def sayable_gone(self, viewer: Viewer) -> bool:
        """Whether this file, deleted since, may be named to them: not one that was in their
        Hidden while Hidden is locked."""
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
    """The one file a run was about, as `OnlyFile.kept` wrote it."""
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
