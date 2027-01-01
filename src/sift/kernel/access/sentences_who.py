# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.access.sentences_pieces import (
    A_STASH_BOX,
    ANOTHER_USER,
    SIFT,
    YOU,
    Line,
    Part,
    Piece,
    _fill,
    and_then,
    capitalized,
    many,
    said,
)
from sift.kernel.access.sentences_retired import retired_words


def by_word(actor: str, name: str | None = None) -> str | None:
    if actor == "you":
        return YOU
    if actor == "sift":
        return SIFT
    if actor == "stash_box":
        return name or A_STASH_BOX
    if actor == "another_user":
        return name or ANOTHER_USER
    return None


FROM_PASS: Mapping[str, str] = {
    "folder": "from a folder name",
    "filename": "from the file's name",
    "metadata": "from file metadata",
    "watermark": "from a watermark",
    "username": "from a username",
    "mirror": "from a folder named after a username",
    "download": "from a download",
    "faces": "from a face",
    "stash": "from a stash-box answer",
    "produced": "while creating a copy",
    "archive": "from a .zip file",
    "shoot": "from a shoot",
    "swap": "by Swap",
    "stash_library": "from a Stash library",
    "stash_unattached": "from a Stash library, on no file there",
    "copy": "from another copy",
    "music_lookup": "from AcoustID",
    "facial_fingerprints": "from facial fingerprints",
}

ANSWER_OF = "answer_of"


def from_answer_of(boxes: object) -> str | None:
    held = [boxes] if isinstance(boxes, str) else boxes if isinstance(boxes, list) else []
    names = [f"{one}'s" for one in held if isinstance(one, str) and one]
    if not names:
        return None
    if len(names) == 1:
        return f" from {names[0]} answer"
    return f" from {', '.join(names[:-1])} and {names[-1]} answers"


FROM_PASS_MANY: Mapping[str, str] = {
    "filename": "from filenames",
    "folder": "from folder names",
}

_BOX_WORDS = frozenset({"stash_box", "stash"})


def from_pass(via: object, count: int = 1) -> str:
    if via is None:
        return ""
    phrase = (FROM_PASS_MANY.get(str(via)) if count != 1 else None) or FROM_PASS.get(str(via))
    return f" {phrase}" if phrase else ""


FROM_ACT: Mapping[str, str] = {
    "compress": "while compressing files",
    "edit": "while editing files",
}


def from_maker(via: object, act: object) -> str:
    if via == "produced" and isinstance(act, str) and act in FROM_ACT:
        return f" {FROM_ACT[act]}"
    return from_pass(via)


SIFT_FROM: Mapping[str, str] = {
    **{word: f"Sift, {phrase}" for word, phrase in FROM_PASS.items()},
    "fingerprint": "Sift, generating fingerprints",
    "photo_set_floor": "Sift, deleting Photo Sets with too few photos",
    "update": "Sift, updating to a new version",
    "music_lookup": "Sift, looking up Songs",
    "backup": "Sift, from Backup and restore",
    "benchmark": "Sift, from the benchmark",
    "insights": "Sift, adding up Insights",
    "move_rule": "Sift, moving finished files",
}


def sift_from(via: object) -> str:
    return SIFT if via is None else SIFT_FROM.get(str(via), SIFT)


STALE_IN_A_TITLE: Mapping[str, str] = {
    "from the file's own name": FROM_PASS["filename"],
    "Set aside": "Discarded",
    "set aside": "discarded",
    "Made a Photo Set": "Created a Photo Set",
    "put back": "restored",
}


def today_words(title: str) -> str:
    for stale, now in STALE_IN_A_TITLE.items():
        title = title.replace(stale, now)
    return retired_words(title)


def _active(by: str | None, active: Part, passive: Part) -> Line:
    if by is None:
        return capitalized(said(passive))
    return said(by, " ", active)


def had_sift(by: str, asked: Part, then: Part = None) -> Line:
    if then is None or then == "":
        return said(by, " had Sift ", asked)
    return said(by, " had Sift ", asked, ", and ", then)


PRESSED_ACTS: Mapping[str, tuple[str, str]] = {
    **dict.fromkeys(("thumbnails", "thumbnail"), ("generate {what} for {file}", "a thumbnail")),
    **dict.fromkeys(("previews", "preview"), ("generate {what} for {file}", "a hover preview")),
    **dict.fromkeys(("sprites", "sprite"), ("generate {what} for {file}", "a scrubber strip")),
    "loop_thumbnail": ("generate {what} for {file}", "a Loop's still"),
    "remux": ("generate {what} for {file}", "a repacked copy"),
    **dict.fromkeys(
        ("fingerprints", "fingerprint_file", "fingerprint_stash_box"),
        ("generate {what} for {file}", "fingerprints"),
    ),
    **dict.fromkeys(
        ("music", "audio_fingerprint"), ("generate {what} for {file}", "a music fingerprint")
    ),
    "music_lookup": ("ask AcoustID about {file}", ""),
    **dict.fromkeys(("faces", "face_scan"), ("look for faces in {file}", "")),
    **dict.fromkeys(("meaning", "semantic_describe"), ("index {file} for Smart Search", "")),
    "semantic_describe_beside": ("index {file} again for Smart Search with the new models", ""),
    **dict.fromkeys(("watermarks", "watermark_read"), ("look for a watermark on {file}", "")),
    **dict.fromkeys(("details", "probe"), ("read the details of {file}", "")),
    "stash_box_scan": ("ask a stash-box about {file}", ""),
}


def pressed_act(passes: Sequence[str], file: Part, *, again: bool = False) -> Line:
    whats: dict[str, list[str]] = {}
    for one in passes:
        if one in PRESSED_ACTS:
            template, what = PRESSED_ACTS[one]
            kept = whats.setdefault(template, [])
            if what and what not in kept:
                kept.append(what)
    if not whats:
        return said("run a task on ", file)
    acts = [
        said(
            _fill(template, {"what": said(and_then(made)), "file": said(file)}),
            " again" if again and template == PRESSED_ACTS["details"][0] else None,
        )
        for template, made in whats.items()
    ]
    return said(*[part for at, act in enumerate(acts) for part in (" and " if at else "", act)])


def times_said(times: int) -> str:
    if times <= 1:
        return ""
    return " twice" if times == 2 else f" {many(times)} times"


def pressed_here(
    by: str, passes: Sequence[str], file: Piece, times: int = 1, *, again: bool = False
) -> Line:
    return said(by, " had Sift ", pressed_act(passes, file, again=again), times_said(times))
