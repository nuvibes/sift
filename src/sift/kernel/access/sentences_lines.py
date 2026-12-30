# SPDX-License-Identifier: AGPL-3.0-or-later
"""One event, said: the line a page draws for a ledger event and the line the feed draws."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access.sentences_downloads import A_FILE, download_line
from sift.kernel.access.sentences_edited import (
    _edited_line,
    _ran_line,
    fields_of,
    passes_of,
    setting_changed,
)
from sift.kernel.access.sentences_failed import Failures, RunFiles, failed_groups, failed_said
from sift.kernel.access.sentences_feed import (
    FEED,
    MACHINE_ACTS,
    Act,
    _template,
    _with_task,
    machine_line,
)
from sift.kernel.access.sentences_file import names_before, recognized_face
from sift.kernel.access.sentences_folded import subject_line_of
from sift.kernel.access.sentences_gone import copies_deleted, deleted_on, deleted_where
from sift.kernel.access.sentences_ledger import (
    A_GONE,
    A_THING,
    FilledField,
    Group,
    Said,
    _filled_in,
    filled_in_fold,
    mention,
)
from sift.kernel.access.sentences_pieces import (
    GUEST_GROUP,
    NOT_NAMED,
    SIFT,
    Line,
    Part,
    Piece,
    _fill,
    capitalized,
    counted_line,
    files,
    listed,
    plural,
    said,
)
from sift.kernel.access.sentences_songs import (
    _song_line,
    boxes_recorded,
    departures_kept,
    merged_line,
    songs_moved,
)
from sift.kernel.access.sentences_sources import nothing_to_fingerprint
from sift.kernel.access.sentences_swaps import (
    _arrived_by_swap,
    _took_back_from,
    _took_back_line,
    swap_ended,
    swap_port,
    swap_started,
    swap_undone,
    swap_waiting,
)
from sift.kernel.access.sentences_things import (
    files_were_on,
    group_of,
    grouped,
    same_slot,
    slot,
    things_named,
    things_said,
    with_its_kind,
)
from sift.kernel.access.sentences_who import pressed_act, today_words
from sift.kernel.text import non_empty_str
from sift.kernel.vocabulary import FINGERPRINTS_EMPTY, Subject
from sift.kernel.where import folder_name


def event_said(
    verb: str,
    *,
    by: str,
    here: str,
    own: Piece,
    task: str | None = None,
    object_kind: str | None = None,
    object_id: str | None = None,
    object_name: str | None = None,
    count: int | None = None,
    subjects: Sequence[Subject] = (),
    about_kind: str | None = None,
    from_object: bool = False,
    title: str = "",
    payload: Mapping[str, object] | None = None,
    counted: str | None = None,
) -> Said:
    """ONE ledger event as a line on the page of a thing it names.

    `here` is which kind of page, and `own` its thing by name; `from_object` is whether that thing
    is the event's OBJECT rather than one of its subjects, in which case the subjects are named.
    `subjects` are the event's other things, read for a delete, for a line read from the object's
    side, and for nothing else, and `count` is said from that side alone. `about_kind` is WHOSE page
    this is, exactly: a delete reads differently on a person's page and on a tag's.
    """
    payload = payload or {}
    obj = (
        mention(Subject(kind=object_kind, id=object_id, name=object_name))  # type: ignore[arg-type]
        if object_kind is not None and object_id is not None
        else None
    )
    others = [mention(one) for one in subjects]
    said_0 = _said_by_its_own(
        verb=verb,
        by=by,
        count=count,
        from_object=from_object,
        title=title,
        payload=payload,
        own=own,
        obj=obj,
        others=others,
    )
    if said_0 is not None:
        return said_0
    said_1 = _said_built(
        verb=verb,
        by=by,
        here=here,
        task=task,
        object_kind=object_kind,
        subjects=subjects,
        about_kind=about_kind,
        from_object=from_object,
        payload=payload,
        own=own,
        obj=obj,
        others=others,
    )
    if said_1 is not None:
        return said_1
    return _said_from_template(
        verb=verb,
        by=by,
        task=task,
        object_kind=object_kind,
        count=count,
        subjects=subjects,
        about_kind=about_kind,
        from_object=from_object,
        payload=payload,
        own=own,
        obj=obj,
        others=others,
        counted=counted,
    )


def _swapped_or_added(
    verb: str, by: str, payload: Mapping[str, object], count: int | None
) -> Said | None:
    if verb == "swap_started":
        return Said(swap_started(by, payload))
    if verb == "swap_ended":
        return Said(swap_ended(payload))
    if verb == "swap_waiting":
        return Said(swap_waiting(payload))
    if verb == "swap_port":
        return Said(swap_port(payload))
    if verb == "swap_undone":
        return Said(swap_undone(by, payload))
    if verb == "added" and (moved := songs_moved(by, payload, count)) is not None:
        return Said(moved)
    if verb == "added" and (departed := departures_kept(by, payload)) is not None:
        return Said(departed)
    if verb == "added" and (boxed := boxes_recorded(by, payload)) is not None:
        return Said(boxed)
    return None


def _said_by_its_own(
    *,
    verb: str,
    by: str,
    count: int | None,
    from_object: bool,
    title: str,
    payload: Mapping[str, object],
    own: Piece,
    obj: Piece | None,
    others: list[Piece],
) -> Said | None:
    """The acts whose line is said by a builder of its own."""
    if verb == "decided":
        return Said(said(today_words(title)) or said(by, " took a decision about ", own))
    if (swapped := _swapped_or_added(verb, by, payload, count)) is not None:
        return swapped
    if verb == "scanned" and payload.get(FINGERPRINTS_EMPTY) is True and not from_object:
        return Said(nothing_to_fingerprint(by, own))
    if verb == "pressed":
        return Said(said(by, " had Sift ", pressed_act(passes_of(payload), own)))
    if verb == "song_named":
        named_on: Part = (listed([(one,) for one in others]) or A_FILE) if from_object else own
        return Said(
            _song_line(
                by,
                non_empty_str(payload.get("song")),
                named_on,
                own if from_object else obj,
                payload.get("source"),
                payload.get("device"),
            )
        )
    return None


def _said_built(
    *,
    verb: str,
    by: str,
    here: str,
    task: str | None,
    object_kind: str | None,
    subjects: Sequence[Subject],
    about_kind: str | None,
    from_object: bool,
    payload: Mapping[str, object],
    own: Piece,
    obj: Piece | None,
    others: list[Piece],
) -> Said | None:
    """:A delete, a download, a merge, a take-back, an edit or a fill."""
    if verb == "deleted":
        gone = next((one for one in subjects if one.kind == "asset"), None)
        file = None if gone is None else mention(gone, gone=True)
        return Said(_with_task(deleted_on(by, own, file, payload), by, verb, task))
    if verb in ("downloaded", "download_failed"):
        file = next((mention(one) for one in subjects if one.kind == "asset"), None)
        return Said(download_line(by, verb, here, obj, file, payload=payload, page=own))
    if verb == "merged":
        if from_object:
            return merged_line(
                by, others=others, here=own, into=None, brought=payload or None, kind=object_kind
            )
        return merged_line(
            by,
            others=(),
            here=own,
            into=obj,
            brought=None,
            kind=None,
            files_brought=payload.get("files"),
        )
    if verb == "removed" and object_kind == "box" and not from_object:
        taken = _took_back_line(by, payload, said(own))
        if taken is not None:
            return Said(taken)
    if verb == "enriched" and object_kind is None and not from_object:
        # The record writers' enrichment names no box (they are handed none), and a stash-box is
        # the only thing that fills a record in, so that much is said and no more.
        return Said(said(by, " filled in ", own, "'s details from a stash-box"))
    if verb == "edited":
        return _edited_line(
            by,
            subjects=listed([(one,) for one in others]) if from_object else said(own),
            object_line=said(own) if from_object else said(obj),
            object_kind=object_kind,
            fields=fields_of(payload),
            fields_kind=(subjects[0].kind if subjects else None) if from_object else about_kind,
            payload=payload,
            task=task,
        )
    return None


def _object_slot(kind: str | None, one: Piece | None) -> dict[str, Line]:
    """The thing an act was done with, in both of its slot's ways; nothing where there is none."""
    if one is None:
        return same_slot("object", ())
    return slot("object", lambda with_kind: with_its_kind(kind, one) if with_kind else said(one))


def _name_before(kind: str | None, payload: Mapping[str, object]) -> str | None:
    """The name a renamed thing had. A folder's is recorded as its whole path, whose folders above
    are not the reader's to know from here, so it is said by its own name."""
    was = non_empty_str(payload.get("before"))
    return folder_name(was) if was and kind == "folder" else was


def _said_from_template(
    *,
    verb: str,
    by: str,
    task: str | None,
    object_kind: str | None,
    count: int | None,
    subjects: Sequence[Subject],
    about_kind: str | None,
    from_object: bool,
    payload: Mapping[str, object],
    own: Piece,
    obj: Piece | None,
    others: list[Piece],
    counted: str | None = None,
) -> Said:
    """Every other act: its FEED template, filled from this vantage; `counted` names what a
    count counts where the act's own word does not (a press counts files)."""
    act = FEED.get(verb)
    counted = counted or (act.counted if act is not None else "files")
    if from_object:
        kinded = [(one.kind, piece) for one, piece in zip(subjects, others, strict=True)]
        slots = _object_slot(object_kind, own) | (
            same_slot("subjects", counted_line(count, counted, others[0] if others else None))
            if count is not None
            else slot(
                "subjects",
                lambda with_kind: things_named(kinded, kind_said=with_kind) or said(NOT_NAMED),
            )
        )
        has_object = True
    else:
        about = slot(
            "subjects",
            lambda with_kind: with_its_kind(about_kind, own) if with_kind else said(own),
        )
        slots = about | _object_slot(object_kind, obj)
        has_object = obj is not None
    first = subjects[0].kind if subjects else about_kind
    template = _template(verb, object_kind, first, has_object, payload, by=by)
    was = _name_before(first, payload)
    # A group's rename carries the name it had as its object, and is worded with the group's lines.
    if verb == "renamed" and GUEST_GROUP not in (object_kind, first):
        template = FEED["renamed"].line if was else FEED["renamed"].alone or template
    line = _fill(template, {**slots, "by": said(by), "was": said(was or "")})
    return Said(
        _arrived_by_swap(
            _with_task(line, by, verb, task, payload, object_kind=object_kind),
            by,
            verb,
            task,
            payload,
        )
    )


#: WHAT AN ACT THAT NAMED NOTHING WAS ABOUT, where the act itself says. A save names its file; the
#: only save that names none is one the workbench's v13 backfill wrote from the save log after the
#: file had gone (`_BACKFILLED_SAVED_FILE` is written only while the log still names it), so it is a
#: file that is gone.
RECORDED_NOTHING: Mapping[str, str] = {"saved": A_GONE["asset"]}


def feed_line(
    verb: str,
    *,
    by: str,
    task: str | None = None,
    subjects: Sequence[tuple[str, Piece]] = (),
    object_kind: str | None = None,
    object_piece: Piece | None = None,
    count: int | None = None,
    title: str = "",
    payload: Mapping[str, object] | None = None,
    sures: Sequence[float | None] | None = None,
    named: Sequence[FilledField] | None = None,
    ran: RunFiles | None = None,
) -> Said:
    """ONE ledger event as a line in the feed, which names everything: the same builder the pages
    use, with every slot a name. `subjects` are (the ledger's kind, the thing as a piece), already
    resolved by the reader: its name now where the row kept none, its address, whether it is gone.

    Which subjects it names: a PREFERENCE where naming all would be untrue (`Act.about_kind`);
    the printed object is never listed again; a decision says its receipt's words with what it was
    about under "Show each"; a face match is said as the file's page says it (`recognized_face`).
    """
    payload = payload or {}
    act = FEED.get(verb)
    preferred = [one for one in subjects if act is not None and one[0] == act.about_kind]
    chosen = preferred or list(subjects)
    printed = None if object_piece is None else (object_kind, object_piece.id)
    # The subjects the line does not print as its object. `kept` falls back to every subject so an
    # act whose one subject IS its object still names it; `others` does not, or a count would say
    # its place twice ("about 40 files in StashDB" on StashDB's own ask).
    others = [one for one in chosen if (one[0], one[1].id) != printed]
    kept = others or chosen
    pieces = [one for _kind, one in kept]
    if verb == "ran":
        return _ran(by, pieces, payload, ran or RunFiles())
    said_early = _feed_own_words(
        verb=verb,
        by=by,
        task=task,
        payload=payload,
        object_kind=object_kind,
        object_piece=object_piece,
        count=count,
        title=title,
        sures=sures,
        subjects=subjects,
        kept=kept,
        pieces=pieces,
    )
    if said_early is not None:
        return said_early
    said_built = _feed_built_lines(
        verb=verb,
        by=by,
        task=task,
        payload=payload,
        object_kind=object_kind,
        object_piece=object_piece,
        count=count,
        named=named,
        kept=kept,
        pieces=pieces,
    )
    if said_built is not None:
        return said_built
    return _feed_template_line(
        verb=verb,
        by=by,
        task=task,
        payload=payload,
        object_kind=object_kind,
        object_piece=object_piece,
        count=count,
        kept=kept,
        pieces=pieces,
        where_counted=others[0][1] if others else None,
        act=act,
        by_line=said(by),
    )


#: The kind of a group of a run's files. Not "asset": the client steps every group of that kind
#: together, as one press's paged files, and a run can have two.
RAN_FILES = "files"


@dataclass(frozen=True, slots=True)
class RunListed(RunFiles):
    """A run's files its reader may be told of, the newest first: those `new` to the library and the
    rest, and whether there were more of each than were kept."""

    new: tuple[Piece, ...] = ()
    files: tuple[Piece, ...] = ()
    more_new: bool = False
    more_files: bool = False
    #: How many of the files kept were deleted since: of the newest ones, where there were more.
    gone: int = 0
    #: The line's own counts for this reader (`files`, `new`), where they are not the run's.
    counted: Mapping[str, int] | None = None


def _run_group(things: tuple[Piece, ...], more: bool, word: str) -> tuple[Group, ...]:
    """One group, headed by how many it lists: a total would count files the reader may not see."""
    if not things:
        return ()
    words = plural(len(things), word, f"{word}s")
    if more:
        words = f"The newest {word if len(things) == 1 else words}"
    return (Group(kind=RAN_FILES, words=words, things=things),)


def _run_groups(ran: RunFiles) -> tuple[Group, ...]:
    """What a run's count of files opens to. "Other" is said only under new ones that are listed, so
    it never tells of new files the reader may not be told of."""
    if not isinstance(ran, RunListed):
        return ()
    return (
        *_run_group(ran.new, ran.more_new, "new file"),
        *_run_group(ran.files, ran.more_files, "other file" if ran.new else "file"),
        *((Group(kind=RAN_FILES, words=_gone_since(ran), things=()),) if ran.gone else ()),
    )


def _gone_since(ran: RunListed) -> str:
    """How many were deleted since. Only the files kept are looked at, so where the run had more
    the words say which ones were."""
    if ran.more_new or ran.more_files:
        return f"{ran.gone:,} of the newest files since deleted"
    return f"{files(ran.gone)} since deleted"


def _ran(by: str, pieces: Sequence[Piece], payload: Mapping[str, object], ran: RunFiles) -> Said:
    """A run, whose count opens to its files, and whose count of failures always opens to
    something: `failed_groups` says so where the reader handed over no reason."""
    failed = ran.failed or Failures(int(str(payload.get("jobs_failed") or 0)))
    run = subject_line_of(pieces) or said("a task")
    if isinstance(ran, RunListed) and ran.counted is not None:
        payload = {**payload, **ran.counted}
    return Said(
        _ran_line(by, run, payload, failed_said(failed, ran.only), ran.only),
        groups=(*_run_groups(ran), *failed_groups(failed)),
    )


def _files_renamed(by: str, files: Sequence[Piece], payload: Mapping[str, object]) -> Said:
    """A batch rename: the one file by both its names, or how many, opening to each by both."""
    was = names_before(payload)
    each = tuple(
        replace(one, text=f"{was[one.id]} to {one.text}") if one.id in was else one for one in files
    )
    if len(each) > 1:
        line = said(by, " renamed ", things_said("asset", each), " together")
        return Said(line, groups=(group_of("asset", each, len(each)),))
    before = was.get(files[0].id or "")
    return Said(said(by, " renamed ", f"{before} to " if before else "", files[0]))


def _feed_own_words(
    *,
    verb: str,
    by: str,
    task: str | None,
    payload: Mapping[str, object],
    object_kind: str | None,
    object_piece: Piece | None,
    count: int | None,
    title: str,
    sures: Sequence[float | None] | None,
    subjects: Sequence[tuple[str, Piece]],
    kept: list[tuple[str, Piece]],
    pieces: list[Piece],
) -> Said | None:
    """The acts whose line is said by a builder of its own, before anything is counted."""
    if verb == "decided":
        return Said(said(today_words(title) or f"{by} took a decision"), groups=grouped(subjects))
    if (swapped := _swapped_or_added(verb, by, payload, count)) is not None:
        return swapped
    if (
        verb == "linked"
        and object_kind == "person"
        and object_piece is not None
        and by == SIFT
        and task == "faces"
    ):
        files_here = [one for kind, one in kept if kind == "asset"]
        return Said(
            recognized_face(
                object_piece, listed([(one,) for one in files_here]) or A_FILE, sures or ()
            )
        )
    # One file's empty read only: a run folded into a count says the run, by the count.
    if verb == "scanned" and payload.get(FINGERPRINTS_EMPTY) is True and count is None and pieces:
        return Said(nothing_to_fingerprint(by, listed([(one,) for one in pieces])))
    if verb == "renamed" and object_piece is None and pieces and kept[0][0] == "asset":
        return _files_renamed(by, pieces, payload)
    if verb == "pressed":
        file = listed([(one,) for one in pieces]) or said(A_THING["asset"])
        again = payload.get("again") is True
        return Said(said(by, " had Sift ", pressed_act(passes_of(payload), file, again=again)))
    if verb == "song_named":
        song = non_empty_str(payload.get("song"))
        return Said(
            _song_line(
                by,
                song,
                listed([(one,) for one in pieces]) or None,
                object_piece,
                payload.get("source"),
                device=payload.get("device"),
            )
        )
    if verb in MACHINE_ACTS:
        return Said(
            machine_line(verb, by, subject_line_of(pieces) or said(A_THING["computer"]), payload)
        )
    return None


def _feed_built_lines(
    *,
    verb: str,
    by: str,
    task: str | None,
    payload: Mapping[str, object],
    object_kind: str | None,
    object_piece: Piece | None,
    count: int | None,
    named: Sequence[FilledField] | None,
    kept: list[tuple[str, Piece]],
    pieces: list[Piece],
) -> Said | None:
    """The acts a stash-box, a take-back, a delete, a download or a merge says."""
    if verb == "enriched" and object_piece is not None and count is None and pieces:
        return Said(
            _filled_in(by, pieces[0], kept[0][0], object_piece, payload, named),
            folded=filled_in_fold(named),
        )
    if verb == "removed" and object_kind == "box" and pieces:
        taken = _took_back_line(by, payload, _took_back_from(payload, said(pieces[0])))
        if taken is not None:
            return Said(taken)
    if verb == "forgot":
        feature = subject_line_of(pieces) or said("a feature")
        took = f" and the names added to {files(count)}" if count else ""
        return Said(said(by, " deleted everything in ", feature, took))
    if verb == "deleted":
        about = (
            counted_line(count, "files") if count is not None else things_named(kept, always=True)
        )
        where = deleted_where(payload, several=count is None and len(kept) > 1)
        copies = copies_deleted(payload, 1)
        return Said(
            _with_task(said(by, " deleted ", copies, about or NOT_NAMED, where), by, verb, task),
            groups=files_were_on(payload),
        )
    if verb in ("downloaded", "download_failed"):
        return Said(
            download_line(
                by, verb, None, object_piece, pieces[0] if pieces else None, payload=payload
            )
        )
    if verb == "merged":
        return merged_line(
            by,
            others=pieces,
            here=None,
            into=object_piece,
            brought=None,
            kind=None,
            files_brought=payload.get("files"),
        )
    return None


def _named_slot(kept: list[tuple[str, Piece]], act: Act | None) -> dict[str, Line]:
    """The subjects by name, each with its kind where the act always says it."""
    always = act is not None and act.kinded
    return slot("subjects", lambda kind: things_named(kept, kind_said=kind, always=always))


def _feed_template_line(
    *,
    verb: str,
    by: str,
    task: str | None,
    payload: Mapping[str, object],
    object_kind: str | None,
    object_piece: Piece | None,
    count: int | None,
    kept: list[tuple[str, Piece]],
    pieces: list[Piece],
    where_counted: Piece | None,
    act: Act | None,
    by_line: Line,
) -> Said:
    """Every other act: its FEED template, filled with what the event named."""
    subject_line = (
        counted_line(count, act.counted if act else "files", where_counted)
        if count is not None
        else listed([(one,) for one in pieces])
    ) or said(RECORDED_NOTHING.get(verb, NOT_NAMED))
    backfilled = verb == "added" and kept and kept[0][0] == "username" and payload.get("backfilled")
    if backfilled and by == SIFT and task is None:
        # A username from before arrivals were recorded, backfilled with no task that could be
        # read: the line says so rather than crediting Sift with an act nobody recorded.
        where: Part = said(" to ", object_piece) if object_piece is not None else None
        return Said(
            capitalized(
                said(
                    things_named(kept, kind_said=True),
                    " was added" if len(kept) == 1 else " were added",
                    where,
                    " before Sift recorded how",
                )
            )
        )
    if verb == "edited" and kept and kept[0][0] == "setting" and "after" in payload:
        return Said(setting_changed(by, pieces[0], payload))
    if verb == "edited":
        return _edited_line(
            by,
            subjects=subject_line,
            object_line=said(object_piece),
            object_kind=object_kind,
            fields=fields_of(payload),
            fields_kind=kept[0][0] if kept else None,
            payload=payload,
            task=task,
        )
    template = _template(
        verb, object_kind, kept[0][0] if kept else None, object_piece is not None, payload, by=by
    )
    was = _name_before(kept[0][0] if kept else None, payload)
    if verb == "renamed" and GUEST_GROUP not in (object_kind, kept[0][0] if kept else None):
        template = FEED["renamed"].line if was else FEED["renamed"].alone or template
    line = _fill(
        template,
        {
            "by": by_line,
            **(
                _named_slot(kept, act)
                if count is None and pieces
                else same_slot("subjects", subject_line)
            ),
            **_object_slot(object_kind, object_piece),
            "was": said(was or ""),
        },
    )
    return Said(
        _arrived_by_swap(
            _with_task(line, by, verb, task, payload, object_kind=object_kind),
            by,
            verb,
            task,
            payload,
        )
    )
