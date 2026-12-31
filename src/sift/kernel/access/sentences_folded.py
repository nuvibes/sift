# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press of many acts, said once: the feed's fold."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import partial

from sift.kernel.access.sentences_edited import _value_said, passes_of, setting_changed
from sift.kernel.access.sentences_feed import (
    FEED,
    MACHINE_ACTS,
    NO_TAIL_INTO,
    TASK_TAIL,
    _template,
    act_says_its_task,
    machine_line,
)
from sift.kernel.access.sentences_gone import (
    EACH_DELETED,
    copies_deleted,
    deleted_where,
    with_clauses,
)
from sift.kernel.access.sentences_ledger import A_THING, Group, Said
from sift.kernel.access.sentences_pieces import (
    SIFT,
    Line,
    Piece,
    _fill,
    counted_line,
    listed,
    many,
    said,
    times,
)
from sift.kernel.access.sentences_songs import _song_line
from sift.kernel.access.sentences_swaps import (
    _arrived_by_swap,
    swap_ended,
    swap_port,
    swap_started,
    swap_waiting,
)
from sift.kernel.access.sentences_things import files_were_on, group_of, slot, things_said
from sift.kernel.access.sentences_who import FROM_PASS_MANY, pressed_act, times_said, today_words
from sift.kernel.text import non_empty_str
from sift.kernel.vocabulary import UPDATE_TO

# --- a press of many acts, said once (the feed's fold) --------------------------------------------

#: What the run of a learning receipt ends in, so the fold keeps what a pass over the faces learned
#: apart from what it recognized. A line from before that holds both, and says "recognized".
_LEARNED = "|learned"


def learning_run(run: str | None) -> str:
    """The run a pass's learning receipts name: the pass's own, marked."""
    return f"{run or ''}{_LEARNED}"


#: A TASK'S PHRASE WHEN IT ACTED ON MANY, with its leading space: `FROM_PASS_MANY`, the one table.
#: A task this has no plural for reads its one phrase, which is still true of each file.
TASK_TAIL_MANY: Mapping[str, str] = {word: f" {phrase}" for word, phrase in FROM_PASS_MANY.items()}


def listed_under(
    objects: Sequence[tuple[str, Piece]],
    objects_total: int,
    subjects: Sequence[tuple[str, Piece]],
    subject_counts: Mapping[str, int],
    *,
    newest: bool = True,
) -> tuple[Group, ...]:
    """WHAT WAS WRITTEN UNDER A RECEIPT, as its line's "Show each": the things its acts were done
    with where there are several (one is already named on the line), then what they were about,
    a group per kind, counted as a folded press counts them. Things done with of several kinds
    are a group each, headed by those listed: only their sum is kept."""
    about: dict[str, list[Piece]] = {}
    for kind, one in subjects:
        about.setdefault(kind, []).append(one)
    found = [
        group_of(kind, things, subject_counts.get(kind, 0), newest=newest)
        for kind, things in about.items()
    ]
    done_with: dict[str, list[Piece]] = {}
    for kind, one in objects:
        done_with.setdefault(kind, []).append(one)
    if objects_total > 1:
        found[:0] = [
            group_of(
                kind, things, objects_total if len(done_with) == 1 else len(things), newest=False
            )
            for kind, things in done_with.items()
        ]
    return tuple(found)


def feed_folded(
    verb: str,
    *,
    by: str,
    task: str | None = None,
    acts: int,
    object_kind: str | None = None,
    objects: Sequence[Piece] = (),
    objects_total: int | None = None,
    subjects: Sequence[tuple[str, Piece]] = (),
    subject_counts: Mapping[str, int] | None = None,
    title: str = "",
    first: Mapping[str, object] | None = None,
    payload: Mapping[str, object] | None = None,
    untold: int = 0,
    newest: bool = True,
) -> Said:
    """ONE PRESS OF MANY ACTS as one line of the feed, with what it stands for under "Show each".

    The press is the reader's (`history_feed.presses_recent`); this says it. The same templates as
    one act (`FEED`), each set of things said by the one rule (`sentences_things`): the one thing
    a press was about by name, several counted ("Sift filed 4,200 files under 23 usernames from
    file names"), and what is counted is what it opens to. The things are in `objects` and
    `subjects` already resolved by the reader and may be only the newest of them;
    `objects_total` and `subject_counts` are how many in all; `newest` False: in no time order.

    A setting says where it started (`first`) and where it was left (`payload`); what each other
    act says of its own is `_folded_own_words`.
    """
    payload = payload or {}
    first = first or {}
    counts = {kind: 0 for kind, _one in subjects} | dict(subject_counts or {})
    by_kind: dict[str, list[Piece]] = {}
    for kind, one in subjects:
        by_kind.setdefault(kind, []).append(one)
    many_objects = (objects_total if objects_total is not None else len(objects)) > 1

    def groups_of(kinds: Sequence[str]) -> tuple[Group, ...]:
        # One thing is named on the line; a decision's words name nothing, so it is listed there.
        fewest = 1 if verb == "decided" else 2
        found = [
            group_of(kind, things, counts.get(kind, 0), newest=newest)
            for kind in kinds
            if max(counts.get(kind, 0), len(things := by_kind.get(kind, []))) >= fewest and things
        ]
        if many_objects and objects and object_kind is not None:
            found.insert(
                0, group_of(object_kind, objects, objects_total or len(objects), newest=False)
            )
        return tuple(found)

    own = _folded_own_words(
        verb=verb,
        by=by,
        acts=acts,
        objects=objects,
        subjects=subjects,
        title=title,
        first=first,
        payload=payload,
        untold=untold,
        counts=counts,
        by_kind=by_kind,
        groups_of=groups_of,
    )
    return own or _folded_from_template(
        verb=verb,
        by=by,
        task=task,
        acts=acts,
        object_kind=object_kind,
        objects=objects,
        objects_total=objects_total,
        payload=payload,
        counts=counts,
        by_kind=by_kind,
        many_objects=many_objects,
        groups_of=groups_of,
    )


def _folded_setting(
    by: str,
    setting: Piece,
    acts: int,
    first: Mapping[str, object],
    payload: Mapping[str, object],
) -> Said:
    """One setting changed several times over a sitting, from its first value to its last."""
    key = payload.get("key")
    # Each end in the words a single line would say it in: the plain value where there is one,
    # else the words its writer kept (a Site's name template, a Site's folder), so a Site's
    # settings given and then removed are caught here as a toggle is.
    left = _value_said(payload.get("after"), key) or non_empty_str(payload.get("after_said"))
    started = _value_said(first.get("before"), key) or non_empty_str(first.get("before_said"))
    if left is not None and started == left:
        # Moved and moved back over the sitting: "from on to on" would read as a change that
        # changed nothing, and the true sentence is that it was tried and left where it was.
        return Said(said(by, " changed ", setting, f" {many(acts)} times, ending at {left}"))
    moved = {
        "key": key,
        "before": first.get("before"),
        "after": payload.get("after"),
        "before_said": first.get("before_said"),
        "after_said": payload.get("after_said"),
        UPDATE_TO: payload.get(UPDATE_TO),
    }
    return Said(setting_changed(by, setting, moved))


def _folded_own_words(
    *,
    verb: str,
    by: str,
    acts: int,
    objects: Sequence[Piece],
    subjects: Sequence[tuple[str, Piece]],
    title: str,
    first: Mapping[str, object],
    payload: Mapping[str, object],
    untold: int,
    counts: dict[str, int],
    by_kind: dict[str, list[Piece]],
    groups_of: Callable[[Sequence[str]], tuple[Group, ...]],
) -> Said | None:
    """The presses whose line is said by a builder of its own: a setting, the backfilled usernames, decisions, a machine act, a swap, a song."""
    if verb == "edited" and "setting" in by_kind and "after" in payload:
        return _folded_setting(by, by_kind["setting"][0], acts, first, payload)
    if verb == "added" and "username" in by_kind and payload.get("backfilled"):
        added = things_said(
            "username", by_kind["username"], counts.get("username", 0), kind_said=True
        )
        one = max(counts.get("username", 0), len(by_kind["username"])) == 1
        return Said(
            said(
                SIFT,
                " recorded how ",
                added,
                " was added" if one else " were added",
                f", and couldn't tell for {many(untold)}" if untold else None,
            ),
            groups=groups_of(["username"]),
        )
    if verb == "decided":
        words = today_words(title) or f"{by} took a decision"
        return Said(
            said(words, times(acts)),
            groups=groups_of(list(by_kind)),
        )
    if verb in MACHINE_ACTS:
        # NEVER FOLDED either (`history_events._FOLD_KEY`): each act on the computer running Sift
        # is one deliberate press. Said as the newest act says it, should a press ever hold two.
        machine = [one for kind, one in subjects if kind == "computer"][:1]
        return Said(
            machine_line(verb, by, subject_line_of(machine) or said(A_THING["computer"]), payload)
        )
    if verb in ("swap_started", "swap_ended"):
        # NEVER FOLDED (`history_events._FOLD_KEY`): each end of each swap is its own line. Said as
        # the newest act says it, should a press ever hold two.
        return Said(swap_started(by, payload) if verb == "swap_started" else swap_ended(payload))
    if verb in ("swap_waiting", "swap_port"):
        # One swap's, by the fold's key: said as the newest says it.
        return Said(swap_waiting(payload) if verb == "swap_waiting" else swap_port(payload))
    if verb == "song_named":
        # ONE SONG FROM ONE PLACE: the fold's key holds the song and what it was named from
        # (`history_events._FOLD_KEY`), so the newest act's song and the one object are the whole
        # press's. The files named are counted and open under "Show each".
        song = non_empty_str(payload.get("song"))
        named = things_said("asset", by_kind.get("asset", []), counts.get("asset", 0) or acts)
        return Said(
            _song_line(
                by,
                song,
                named,
                objects[0] if objects else None,
                payload.get("source"),
                device=payload.get("device"),
            ),
            groups=groups_of(["asset"]),
        )

    return None


def _pressed(
    by: str,
    acts: int,
    payload: Mapping[str, object],
    counts: dict[str, int],
    by_kind: dict[str, list[Piece]],
    groups_of: Callable[[Sequence[str]], tuple[Group, ...]],
) -> Said:
    """Presses of the same passes, by the passes they ran: one file pressed again names the file
    and how many times, as its own page does; a run over many files counts them."""
    files = counts.get("asset", 0)
    named = by_kind.get("asset", [])
    file_line = things_said("asset", named, files)
    did = pressed_act(passes_of(payload), file_line, again=payload.get("again") is True)
    if files == 1 and named:
        return Said(said(by, " had Sift ", did, times_said(acts)))
    return Said(
        said(by, " had Sift ", did),
        groups=groups_of(["asset"]),
    )


def _tailed(
    by: str, task: str | None, verb: str, object_kind: str | None, *, recognized: bool
) -> bool:
    """Whether the task that wrote a fold is said at its back. "recognized" already says it was a
    face: not "Sift recognized 4 people in 8 files from a face", as one match's own line says no
    task."""
    return (
        by == SIFT
        and task is not None
        and not act_says_its_task(verb, object_kind)
        and not recognized
        and (task, object_kind) not in NO_TAIL_INTO
    )


def _kinds_deleted(things: Mapping[str, Line], payload: Mapping[str, object]) -> Line:
    """Things of several kinds one press deleted, each with its own clause: those with one last, so
    no clause reads as another thing's."""
    clauses = {
        kind: clause
        for kind, held in _each_deleted(payload).items()
        if kind in things and (clause := deleted_where(held))
    }
    told = with_clauses([(things[kind], clause) for kind, clause in clauses.items()])
    return listed([*(one for kind, one in things.items() if kind not in clauses), *told])


def _each_deleted(payload: Mapping[str, object]) -> dict[str, Mapping[str, object]]:
    held = payload.get(EACH_DELETED)
    each = held if isinstance(held, Mapping) else {}
    return {str(kind): one for kind, one in each.items() if isinstance(one, Mapping)}


def _files_of_each(payload: Mapping[str, object]) -> tuple[Group, ...]:
    return tuple(one for held in _each_deleted(payload).values() for one in files_were_on(held))


def _folded_delete(
    by: str,
    acts: int,
    things: Mapping[str, Line],
    payload: Mapping[str, object],
    files_deleted: int,
) -> Line:
    """Many deletes: `things` is what each kind of them is said as."""
    if len(things) > 1:
        return said(by, " deleted ", _kinds_deleted(things, payload))
    what = listed(list(things.values())) or counted_line(acts, "files")
    floor = payload.get("under_floor")
    if not isinstance(floor, int) or isinstance(floor, bool):
        copies = copies_deleted(payload, files_deleted)
        return said(by, " deleted ", copies, what, deleted_where(payload, several=acts > 1))
    # The floor deletes the SET, never a photo: said on the line, because "deleted 700 Photo Sets"
    # read alone is 700 losses to whoever reads it.
    why = f" with fewer than {many(floor)} photos and left every photo in place"
    return said(by, " deleted ", what, why)


def _from_templates(
    verb: str,
    by: str,
    object_kind: str | None,
    kinds: Sequence[str],
    payload: Mapping[str, object],
    subjects_said: Callable[[Sequence[str], bool], Line],
    objects_said: Callable[[bool], Line],
) -> Line:
    """The act's template with its things in it. Kinds the act words apart are a clause each: a
    group of guests is created, never "added to the library" beside a tag."""
    has_object = bool(objects_said(False))
    worded: dict[str, list[str]] = {}
    each: Sequence[str | None] = kinds or [None]
    for kind in each:
        # `by` too: a save says whose device it went to, or a fold of your own saves would say
        # "their device".
        template = _template(verb, object_kind, kind, has_object, payload, by=by)
        worded.setdefault(template, []).extend([kind] if kind else [])

    def filled(template: str, of: Sequence[str]) -> Line:
        subjects = slot("subjects", partial(subjects_said, of))
        return _fill(template, {"by": said(by), **subjects, **slot("object", objects_said)})

    if len(worded) == 1:
        return filled(*worded.popitem())
    clauses = [filled(template.removeprefix("{by} "), of) for template, of in worded.items()]
    return said(by, " ", listed(clauses, None))


def _recognized(by: str, payload: Mapping[str, object], files: Line, people: Line) -> Line:
    """What a pass did with faces: the people recognized, or what the pass learned of them."""
    if str(payload.get("run") or "").endswith(_LEARNED):
        return said(by, " added faces in ", files, " to the reference pictures of ", people)
    return said(by, " recognized ", people, " in ", files)


def _folded_from_template(
    *,
    verb: str,
    by: str,
    task: str | None,
    acts: int,
    object_kind: str | None,
    objects: Sequence[Piece],
    objects_total: int | None,
    payload: Mapping[str, object],
    counts: dict[str, int],
    by_kind: dict[str, list[Piece]],
    many_objects: bool,
    groups_of: Callable[[Sequence[str]], tuple[Group, ...]],
) -> Said:
    """Every other press: its FEED template, the subjects and objects counted."""
    if verb == "pressed":
        if "asset" not in by_kind and object_kind == "asset":
            by_kind = {**by_kind, "asset": list(objects)}
        return _pressed(by, acts, payload, counts, by_kind, groups_of)
    act = FEED.get(verb)
    preferred = act.about_kind if act is not None and act.about_kind in by_kind else None
    kinds = [preferred] if preferred else [kind for kind in by_kind if kind != object_kind]
    kinds = kinds or list(by_kind)
    always = act is not None and act.kinded

    def subjects_said(of: Sequence[str], with_kind: bool) -> Line:
        # A press whose acts recorded no subject this viewer may be told about still says how
        # many: in the words the act counts in ("3 files"), never "3 times".
        return listed(
            [
                things_said(k, by_kind[k], counts.get(k, 0), kind_said=with_kind, always=always)
                for k in of
            ]
        ) or counted_line(acts, act.counted if act is not None else "files")

    def objects_said(with_kind: bool) -> Line:
        if not objects or object_kind is None:
            return ()
        return things_said(object_kind, objects, objects_total, kind_said=with_kind)

    recognized = verb == "linked" and object_kind == "person" and by == SIFT and task == "faces"
    if verb == "deleted":
        named = {k: things_said(k, by_kind[k], counts.get(k, 0), always=True) for k in kinds}
        line = _folded_delete(by, acts, named, payload, counts.get("asset", 0))
    elif recognized:
        line = _recognized(by, payload, subjects_said(kinds, False), objects_said(False))
    elif verb == "enriched" and not many_objects and objects and objects[0].text == by:
        # A box filling in on its own is the line's actor and its object both: said once, as one
        # act says it (`_filled_in`), never "FansDB filled in 3 Sites from FansDB".
        line = said(by, " filled in ", subjects_said(kinds, False))
    else:
        line = _from_templates(verb, by, object_kind, kinds, payload, subjects_said, objects_said)
    if _tailed(by, task, verb, object_kind, recognized=recognized):
        # Several acts on one file read one file's name: "from the file's name".
        several = None if counts.get("asset", 0) == 1 else TASK_TAIL_MANY.get(task or "")
        line = said(line, several or TASK_TAIL.get(task or "", ""))
    # ONE SWAP'S ARRIVALS FOLD APART FROM ANOTHER'S (the fold key holds the session), so the newest
    # act's device is the whole press's: "Sift added 38 files to the library by Swap from device".
    line = _arrived_by_swap(line, by, verb, task, payload)
    return Said(line, groups=groups_of(kinds) + _files_of_each(payload))


def subject_line_of(pieces: Sequence[Piece]) -> Line:
    """Several things said as a list, folded past `FEED_MOST`."""
    return listed([(one,) for one in pieces])
