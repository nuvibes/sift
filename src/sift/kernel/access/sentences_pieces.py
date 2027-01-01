# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from urllib.parse import quote

GUEST_GROUP = "guest_group"

SIFT = "Sift"

YOU = "You"

A_STASH_BOX = "A stash-box"

ANOTHER_USER = "Another user"

NOT_NAMED = "an unnamed thing"

THE_TOP = "the top of the library"


@dataclass(frozen=True, slots=True)
class Piece:
    text: str
    kind: str | None = None
    id: str | None = None
    href: str | None = None
    gone: bool = False
    rest: tuple[Piece, ...] = ()
    lead: str = ""


class Username(str):
    user_id: str

    def __new__(cls, name: str, user_id: str) -> Username:
        made = super().__new__(cls, name)
        made.user_id = user_id
        return made


Line = tuple[Piece, ...]

Part = str | Piece | Sequence[Piece] | None


def _plain(one: Piece) -> bool:
    return one.kind is None and one.href is None and not one.rest


def said(*parts: Part) -> Line:
    out: list[Piece] = []
    for part in parts:
        if part is None or part == "":
            continue
        pieces: Sequence[Piece] = (
            (Piece(str(part), kind="login", id=part.user_id, href=USERS_PANE["login"]),)
            if isinstance(part, Username)
            else (Piece(part),)
            if isinstance(part, str)
            else (part,)
            if isinstance(part, Piece)
            else part
        )
        for one in pieces:
            if not one.text and not one.rest:
                continue
            if out and _plain(one) and _plain(out[-1]):
                out[-1] = Piece(out[-1].text + one.text)
            else:
                out.append(one)
    return tuple(out)


def text_of(line: Sequence[Piece]) -> str:
    return "".join(one.lead + one.text for one in line)


def thing(
    kind: str, thing_id: str, name: str, *, href: str | None = None, gone: bool = False
) -> Piece:
    return Piece(text=name or NOT_NAMED, kind=kind, id=thing_id, href=href, gone=gone)


def things_in(line: Sequence[Piece]) -> tuple[Piece, ...]:
    found: list[Piece] = []
    for one in line:
        if one.kind is not None:
            found.append(one)
        found.extend(things_in(one.rest))
    return tuple(found)


def capitalized(line: Line) -> Line:
    if not line or line[0].kind is not None or not line[0].text:
        return line
    head = line[0]
    return (replace(head, text=head.text[:1].upper() + head.text[1:]), *line[1:])


FEED_MOST = 5


def listed(items: Sequence[Line], most: int | None = FEED_MOST) -> Line:
    if not items:
        return ()
    if most is None or len(items) <= most + 1:
        return said(*_joined(items))
    shown, hidden = items[:most], items[most:]
    rest = said(*_joined(hidden, lead=", ", last=" and "))
    return said(
        *_joined(shown, last=", "),
        Piece(text=f"{many(len(hidden))} more", rest=rest, lead=" and "),
    )


def _joined(items: Sequence[Line], lead: str = "", last: str = " and ") -> list[Part]:
    parts: list[Part] = []
    for at, one in enumerate(items):
        if at == 0:
            parts.append(lead or None)
        else:
            parts.append(last if at == len(items) - 1 else ", ")
        parts.extend(one)
    return parts


def many(count: int) -> str:
    return f"{count:,}"


def plural(count: int, one: str, more: str, *, number: Callable[[int], str] = many) -> str:
    return f"1 {one}" if count == 1 else f"{number(count)} {more}"


def files(count: int) -> str:
    return plural(count, "file", "files")


def people(count: int) -> str:
    return plural(count, "Person", "People")


def tags(count: int) -> str:
    return "1 Tag" if count == 1 else f"{many(count)} Tags"


def usernames(count: int) -> str:
    return "1 username" if count == 1 else f"{many(count)} usernames"


def faces(count: int) -> str:
    return "a face" if count == 1 else f"{many(count)} faces"


def may_be_faces(person: Part, person_id: str, count: int = 1) -> Line:
    question = thing(
        "faces", person_id, faces(count), href=faces_of_person(person_id, FACES_WAITING)
    )
    return said(question, " that may be ", person)


def counted_faces(count: int) -> str:
    return "1 face" if count == 1 else f"{many(count)} faces"


def the_faces(count: int) -> str:
    return "the face" if count == 1 else "the faces"


def and_then(parts: Sequence[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def _were(count: int) -> str:
    return "was" if count == 1 else "were"


def _value(text: str) -> str:
    return quote(text, safe="")


def files_of_username(username_id: str) -> str:
    return f"/browse?username={_value(username_id)}"


def username_opens(username_id: str, person_id: str | None) -> str:
    if person_id:
        return f"/people/{_value(person_id)}"
    return files_of_username(username_id)


def files_in_folder(folder_id: str) -> str:
    return f"/browse?in={_value(folder_id)}"


def folder_named(folder_id: str, words: str) -> Piece:
    return thing("folder", folder_id, words, href=files_in_folder(folder_id))


USERS_PANE: Mapping[str, str] = {
    "login": "/settings/users#users.guests",
    GUEST_GROUP: "/settings/users#users.groups",
}


def download_row(download_id: str) -> str:
    return f"/downloads?row={_value(download_id)}"


FACES_CONFIRMED = "confirmed"

FACES_MATCHED = "matched"

FACES_WAITING = "suggested"


def faces_of_person(person_id: str, show: str) -> str:
    return f"/organize/known-people/{_value(person_id)}?show={_value(show)}"


VANTAGE_FILE = "file"

VANTAGE_PERSON = "person"

VANTAGE_ENTITY = "entity"


def _fill(template: str, slots: Mapping[str, Line]) -> Line:
    parts: list[Part] = []
    for at, chunk in enumerate(re.split(r"\{((?:the )?\w+)\}", template)):
        parts.extend(slots.get(chunk, ()) if at % 2 else (chunk,))
    return said(*parts)


def counted_line(count: int, counted: str, where: Part = None) -> Line:
    number = f"{many(count)} {counted.removesuffix('s') if count == 1 else counted}"
    return said(number, " in ", where) if where else said(number)


_SAID_TIMES = ", {n} times"


def times(count: int) -> str:
    return _SAID_TIMES.format(n=many(count))
