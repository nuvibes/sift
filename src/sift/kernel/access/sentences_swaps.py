# SPDX-License-Identifier: AGPL-3.0-or-later
"""The lines for a swap with another Sift, and for a file taken back."""

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.access.sentences_pieces import (
    SIFT,
    Line,
    Piece,
    and_then,
    capitalized,
    counted_line,
    files,
    listed,
    many,
    said,
)
from sift.kernel.access.sentences_things import counted
from sift.kernel.access.sentences_who import _active, from_pass
from sift.kernel.text import non_empty_str

# --- a swap with another Sift: the other install is named by its device id and nothing else -----

#: The task word a swap's own acts are recorded under (`vocabulary.VIA_SWAP`).
SWAP = "swap"

#: How each way a swap can end is said: `{swap}` the swap and its device, `{moved}` what crossed,
#: `{after}` how far a lost connection got, `{word}` "exchange" or "swap".
SWAP_ENDED: Mapping[str, str] = {
    "done": "{swap} ended: {moved}",
    # This side pressed End the swap, or Cancel on Activity. "This device" rather than "You": the
    # record keeps that THIS side ended it, not which of this install's users pressed it.
    "ended by you": "This device ended {swap}: {moved}",
    "ended by them": "{other} ended the {word}: {moved}",
    "lost": "{swap} lost the connection {after}",
    # The code is compared before anything is offered, so nothing crosses on a refusal.
    "refused": "{swap} ended with nothing sent, because the codes didn't match",
    # Another device answered the token: no code was compared, so this is not a refusal.
    "wrong device": "{swap} ended with nothing sent, because a different device answered",
    # The host's token ran out, or the guest's was used: nothing connected, so nothing was lost.
    "expired": "{swap} ended with nothing sent, because nobody joined in time",
    "used": "{swap} ended with nothing sent, because the Swap had been joined already",
    # Each joining is a guess at the code, so a token tried too often ends the swap.
    "tried": "{swap} ended with nothing sent, after too many tries to join",
    # A write on the receiving side found no room: the swap ends rather than dialling again.
    "disk full": "{swap} stopped: this device ran out of disk space",
    # A swap that sends and receives, and the other device's Sift cannot send back.
    "older": "{swap} ended with nothing sent, because the other person's Sift can't send files back",
    # The two Sifts speak different versions of a swap: which side needs updating.
    "theirs older": "{swap} ended with nothing sent, because the other person's Sift needs updating",
    "mine older": "{swap} ended with nothing sent, because this device's Sift needs updating",
    # Their Sift turned the token's key down: a token of a swap it had ended, or another one.
    "not taken": "{swap} ended with nothing sent, because the other person's Sift didn't let this device join",
    # The guest's joining dial never got through: no connection was ever made.
    "not reached": "{swap} ended with nothing sent, because the other person's Sift couldn't be reached",
    "tunnel down": (
        "{swap} ended with nothing sent, because this device's tunnel couldn't carry the Swap"
    ),
    # This device's own key would not open when the swap's task came to sign with it.
    "device key": "{swap} ended with nothing sent, because this device's key couldn't be opened",
    # Swap again: a device other than the one the swap was for tried its token, and was refused.
    "other guest": "{swap} ended with nothing sent, because the wrong device tried to join",
}


def _files_moved(payload: Mapping[str, object]) -> int | None:
    """How many files a swap moved, where the payload says; never a flag read as a number."""
    count = payload.get("files")
    return count if isinstance(count, int) and not isinstance(count, bool) else None


def _files_back(payload: Mapping[str, object]) -> int | None:
    """How many files crossed back in a swap that sends and receives; None for a one-way swap."""
    count = payload.get("back")
    return count if isinstance(count, int) and not isinstance(count, bool) else None


def _both_ways(sent: int | None, received: int | None) -> str:
    """What a swap that sends and receives moved, from this side: "38 files sent and 4 received"."""
    if not sent and not received:
        return "nothing sent or received"
    if not sent:
        return f"nothing sent and {files(received or 0)} received"
    if not received:
        return f"{files(sent)} sent and nothing received"
    return f"{files(sent)} sent and {many(received)} received"


def _from_device(payload: Mapping[str, object]) -> str:
    """ " from device ABCD-EFGH-...", or nothing where the payload names no device."""
    device = non_empty_str(payload.get("device"))
    return f" from device {device}" if device else ""


def swap_started(by: str | None, payload: Mapping[str, object]) -> Line:
    """ "You started a swap" (or "an exchange") on the host's side, "You joined a swap from device
    ABCD-EFGH-..." on the guest's."""
    if payload.get("role") == "guest":
        whence = _from_device(payload)
        return _active(by, said("joined a Swap", whence), said("a Swap was joined", whence))
    if payload.get("two_way") is True:
        return _active(by, "started an exchange", "an exchange was started")
    return _active(by, "started a Swap", "a Swap was started")


def _the_swap(payload: Mapping[str, object]) -> str:
    device = non_empty_str(payload.get("device"))
    return f"the Swap with device {device}" if device else "the Swap"


def swap_waiting(payload: Mapping[str, object]) -> Line:
    """A swap cut off long enough that it now needs a new token to be joined again."""
    return capitalized(
        said(f"{_the_swap(payload)} lost the connection and is waiting for a new token")
    )


def swap_port(payload: Mapping[str, object]) -> Line:
    """Whether a swap hosted again got the port it had, and what that means: never the port."""
    kept = payload.get("same") is True
    after = (
        "kept the same port after the connection dropped, so the same token still works"
        if kept
        else "was given a new port after the connection dropped, so the token changed"
    )
    return capitalized(said(f"{_the_swap(payload)} {after}"))


def swap_ended(payload: Mapping[str, object]) -> Line:
    """How a swap ended and what crossed, from this device's side. A swap that sent and received is
    an exchange; a reason this build has no words for says only that it ended."""
    device = non_empty_str(payload.get("device"))
    count = _files_moved(payload)
    guest = payload.get("role") == "guest"
    direction = "received" if guest else "sent"
    if payload.get("only") in ("send", "receive"):
        # A swap one way from the guest to the host: this side said which way its files went.
        direction = "sent" if payload.get("only") == "send" else "received"
    moved = f"{files(count)} {direction}" if count else f"nothing {direction}"
    after = f"after {files(count)}" if count else f"with nothing {direction}"
    # A swap that sends and receives says both: `files` crossed from the host to the guest and
    # `back` from the guest to the host, so which is "sent" depends on whose record this is.
    back = _files_back(payload)
    if back is not None:
        moved = _both_ways(back, count) if guest else _both_ways(count, back)
        after = f"with {moved}"
    word = "Swap" if back is None else "exchange"
    template = SWAP_ENDED.get(str(payload.get("reason")), "{swap} ended")
    return capitalized(
        said(
            template.format(
                swap=f"the {word} with device {device}" if device else f"the {word}",
                other=f"Device {device}" if device else "The other device",
                word=word,
                moved=moved,
                after=after,
            )
        )
    )


def added_by(file: Piece, task: str, payload: Mapping[str, object]) -> Line:
    """A file's arrival where the ledger says which task brought it in: "Sift added beach.mp4 to the
    library by swap from device ABCD-EFGH-..."."""
    return said(SIFT, " added ", file, " to the library", from_pass(task), _from_device(payload))


def _arrived_by_swap(
    line: Line, by: str | None, verb: str, task: str | None, payload: Mapping[str, object]
) -> Line:
    """An arrival by swap, with the device it came from said at the back of the line."""
    if verb != "added" or by != SIFT or task != SWAP:
        return line
    return said(line, _from_device(payload))


#: The payload key a taken-back stash-box answer carries, and its reason: matched on the picture
#: alone, or taken back by a person (`BY_HAND`); `files` counts a take-back over many.
TOOK_BACK = "took_back"

PICTURE_ALONE = "picture"

BY_HAND = "hand"


def took_back_said(
    payload: Mapping[str, object], file: str | None = None
) -> tuple[list[str], str | None] | None:
    """The boxes a take-back names and the reason it gives, or None where the payload is not one;
    on one file's page, only the boxes that spoke about that file (`by_file`)."""
    reason = payload.get(TOOK_BACK)
    if reason not in (PICTURE_ALONE, BY_HAND):
        return None
    raw = payload.get("boxes")
    by_file = payload.get("by_file")
    if file is not None and isinstance(by_file, Mapping) and isinstance(by_file.get(file), list):
        raw = by_file[file]
    boxes = [str(one) for one in raw if one] if isinstance(raw, list) else []
    answer = "each answer" if len(boxes) > 1 else "the answer"
    why = f", because {answer} matched on the picture alone" if reason == PICTURE_ALONE else None
    return boxes, why


def _took_back_line(by: str, payload: Mapping[str, object], about: Line) -> Line | None:
    """A stash-box answer taken back off a file, with the boxes it came from, or None where the
    payload is not one."""
    took = took_back_said(payload)
    if took is None:
        return None
    boxes, why = took
    which = listed([said(one) for one in boxes]) or said("a stash-box")
    return said(by, undid_answers(len(boxes)), which, " gave about ", about, why)


def undid_answers(boxes: int) -> str:
    return " undid the answers " if boxes > 1 else " undid the answer "


def _took_back_from(payload: Mapping[str, object], first: Line) -> Line:
    """What a take-back's feed line is about: the one file it names, or how many it took back."""
    many = payload.get("files")
    return counted_line(many, "files") if isinstance(many, int) and many > 1 else first


def swap_undone(by: str | None, payload: Mapping[str, object]) -> Line:
    """A swap taken back on this device: the files it landed removed, with what it had made."""
    count = int(str(payload.get("files") or 0))
    made = [
        counted(kind, n)
        for kind, n in (
            ("person", int(str(payload.get("people") or 0))),
            ("site", int(str(payload.get("sites") or 0))),
        )
        if n
    ]
    tail = f", with the {and_then(made)} the Swap created" if made else ""
    return capitalized(
        said(
            by or "This device",
            " undid the Swap",
            _from_device(payload),
            f": {files(count)} removed{tail}",
        )
    )
