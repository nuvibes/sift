# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the search box offers while somebody types: the word under the caret and the filters that
match it."""

from __future__ import annotations

from dataclasses import dataclass

from sift.slices.search.filter_fields import ALIASES, Field
from sift.slices.search.filter_parse import _OR, _as_field, _scan, _unquote


@dataclass(frozen=True, slots=True)
class Caret:
    """Where the caret is, for the dropdown: which token, what has been typed of its value, and
    where in the line that token starts."""

    field: Field
    prefix: str
    at: int


def token_prefix(text: str) -> Caret | None:
    """The token the caret is sitting in, for the search box."""
    pieces = _scan(text)
    if not pieces or (text and text[-1].isspace()):
        return None
    begin, last = pieces[-1]
    negated = last.startswith("-")
    body = last[1:] if negated else last
    name, colon, value = body.partition(":")
    if not colon:
        return None
    found = _as_field(_unquote(name))
    if found is None:
        return None
    return Caret(field=found, prefix=_unquote(value).strip(), at=begin + (1 if negated else 0))


@dataclass(frozen=True, slots=True)
class Word:
    """A bare word the caret is sitting on, for offering the entities it could become."""

    prefix: str
    at: int


def word_prefix(text: str) -> Word | None:
    """The bare word the caret is on, if it is on one and not inside a `field:` token."""
    pieces = _scan(text)
    if not pieces or (text and text[-1].isspace()):
        return None
    begin, last = pieces[-1]
    body = last[1:] if last.startswith("-") else last
    name, colon, _ = body.partition(":")
    if colon and _as_field(_unquote(name)) is not None:
        return None
    word = _unquote(last).strip()
    if not word:
        return None
    return Word(prefix=word, at=begin)


def phrase_prefix(text: str) -> Word | None:
    """The whole run of plain words at the end of the line, rather than only the last of them."""
    pieces = _scan(text)
    if not pieces or (text and text[-1].isspace()):
        return None

    first = len(pieces)
    for index in range(len(pieces) - 1, -1, -1):
        _, raw = pieces[index]
        body = raw[1:] if raw.startswith("-") else raw
        name, colon, _ = body.partition(":")
        if colon and _as_field(_unquote(name)) is not None:
            break
        if _unquote(raw).strip().lower() == _OR:
            break
        first = index

    if first >= len(pieces) - 1:
        return None
    at = pieces[first][0]
    phrase = text[at:].strip()
    return Word(prefix=phrase, at=at) if phrase else None


# --- the filters themselves, as something to offer ---------------------------------------------


@dataclass(frozen=True, slots=True)
class FilterHelp:
    """One filter, described for somebody who has never seen the query language."""

    field: Field
    label: str
    hint: str
    example: str
    #: Where a filter that takes an id is written, drawn after its bare token instead of an id.
    set_from: str | None = None

    def __post_init__(self) -> None:
        """Refuse a label the parser would not take, at import."""
        spelling = _spelling(self.label)
        if spelling != self.field.value and ALIASES.get(spelling) is not self.field:
            raise ValueError(
                f"the label {self.label!r} is not a spelling of {self.field.value!r}: "
                f"add {spelling!r} to ALIASES, or the dropdown will teach a word the parser refuses"
            )


def _spelling(label: str) -> str:
    """The token a label is written as: lowercased, underscores for the spaces."""
    return label.strip().casefold().replace(" ", "_")


#: Every filter, in the order they are worth learning.
FILTERS: tuple[FilterHelp, ...] = (
    FilterHelp(Field.TAGS, "Tags", "A Tag on the file", "tags:beach"),
    FilterHelp(Field.PEOPLE, "People", "A Person in the file", "people:alex"),
    FilterHelp(Field.SITES, "Sites", "The Site the file came from", "sites:youtube"),
    FilterHelp(
        Field.COLLECTIONS, "Collections", "A Collection the file is in", "collections:summer"
    ),
    FilterHelp(
        Field.PHOTO_SETS,
        "Photo Sets",
        "A Photo Set the file is in",
        "photo_sets:beach",
    ),
    # The label is the token written for reading (`_one_name`), so it stays "Songs" although the
    # page is Music: "Music" is already `music:`'s label, the Music field of a file.
    FilterHelp(Field.SONGS, "Songs", "The Song in the file", "songs:blue"),
    FilterHelp(Field.ARTISTS, "Artists", "The artist of the file's Song", 'artists:"tamsin rowe"'),
    FilterHelp(
        Field.USERNAMES,
        "Usernames",
        "The username the file came from",
        "usernames:harbourlights",
    ),
    FilterHelp(
        Field.LOOPS,
        "Loops",
        "Videos with a Loop",
        "loops:any",
    ),
    FilterHelp(Field.IN, "Folder", "A folder in your library", "in:videos"),
    FilterHelp(Field.MEDIA, "Media type", "Video, image or GIF", "media:video"),
    FilterHelp(
        Field.FILETYPE, "File type", "The kind of file, such as MP4 or JPEG", "filetype:mp4"
    ),
    FilterHelp(
        Field.RATING, "Rating", "Your rating, exactly or at least this many stars", "rating:4+"
    ),
    # The label is two words so that it reads, and `_spelling` turns it back into the token, which
    # is what makes typing what the panel taught you work.
    FilterHelp(
        Field.O_COUNT, "O count", "Your O count, exactly or at least this many", "o_count:5+"
    ),
    FilterHelp(Field.FAV, "Favorites", "Whether the file is in your Favorites", "fav:yes"),
    FilterHelp(
        Field.SHARING,
        "Sharing status",
        "Shared with a guest, restricted, or neither",
        "sharing:shared",
    ),
    FilterHelp(Field.DURATION, "Duration", "The length of the video", "duration:2m+"),
    FilterHelp(Field.ADDED, "Added", "The date you imported the file", "added:7d"),
    FilterHelp(Field.RESOLUTION, "Resolution", "The resolution", "resolution:4k"),
    FilterHelp(Field.SIZE, "File size", "The size of the file", "size:500mb+"),
    FilterHelp(Field.VCODEC, "Video codec", "The video codec", "vcodec:h264"),
    FilterHelp(Field.ACODEC, "Audio codec", "The audio codec, or none", "acodec:none"),
    FilterHelp(Field.TITLE, "Title", "The file's title, not its filename", "title:holiday"),
    FilterHelp(Field.MUSIC, "Music", "The Song in the file", 'music:"night drive"'),
    # Quoted, and it is the only example here that needs to be. Every other filter takes a
    # single word; a track name is usually several, and unquoted `music:night drive` parses as
    # `music:night` with a stray `drive` as free text, which filters to nothing and looks like
    # the filter not working. An example somebody copies has to be one that runs.
    FilterHelp(Field.FILENAME, "Filename", "The filename", "filename:holiday"),
    # "View status" rather than "Viewed": the column this names answers WHICH of several states a
    # file is in, and a heading that is one of those states reads as a filter for that state.
    FilterHelp(
        Field.VIEWED,
        "View status",
        "Not viewed, in progress or done",
        "viewed:started",
    ),
    FilterHelp(
        Field.ORIENTATION, "Orientation", "Landscape, portrait or square", "orientation:portrait"
    ),
    FilterHelp(
        Field.ENRICHED,
        "Enriched by",
        "A stash-box, AcoustID, or something Sift recognized, such as a face, folder"
        " name, filename or watermark",
        "enriched:stash",
    ),
    FilterHelp(
        Field.CREATED,
        "Created by",
        "A copy you created, a download, a Swap, or a library folder",
        "created:download",
    ),
    # It counts `stash_box_scans`, one row per box ASKED, and the label says that question. Counting
    # `enrichment_runs` (a box that ENRICHED something) under "Never enriched" would contradict the
    # "Enriched by" column in plain sight. `enrichment:` still parses (`ALIASES` keeps it), so a
    # saved search and a shared link written under the old name go on meaning what they meant.
    FilterHelp(
        Field.ENRICHMENT,
        "Asked a stash-box",
        "Lookups off, never looked up, or how recently Sift looked up the file on a stash-box",
        "enrichment:never",
    ),
    # The file's release date, as a year. `production_date` is a record field and not a filter;
    # see `Field.RELEASED` for why there is only one year word.
    FilterHelp(Field.RELEASED, "Released", "The file's release year", "released:2021"),
    # The four that take an id are written by a click, so their row says where instead of an id.
    FilterHelp(
        Field.NETWORK,
        "Network",
        "Files from every Site in one network",
        "network:",
        set_from="from the Network column",
    ),
    FilterHelp(
        Field.SAME_MUSIC,
        "Same music",
        "Files with the same Song as another file",
        "same_music:",
        set_from="from a file",
    ),
    FilterHelp(
        Field.LIKE,
        "Similar to this",
        "Files similar to another file",
        "like:",
        set_from="from a file",
    ),
    # The files one product gave up on. Written by the count in the Importing pane's sentence
    # ("24 files couldn't have thumbnails generated and are left out"), and typeable.
    FilterHelp(
        Field.LEFT_OUT,
        "Failed",
        "Files that failed a Generate or Identify task",
        "left_out:thumbnails",
    ),
    FilterHelp(
        Field.UNNAMED_FACE,
        "Face still unnamed",
        "Files Sift added to a Person by folder name that also have an unnamed face",
        "unnamed_face:",
        set_from="from a Person",
    ),
    # WHAT THE PEOPLE ON A FILE ARE LIKE. Last, and in the order the person record declares them,
    # because these answer a question about somebody rather than about the file, and somebody
    # reading the list for the first time is looking for the file's own properties.
    FilterHelp(Field.GENDER, "Gender", "The gender of a Person in the file", "gender:female"),
    FilterHelp(Field.HAIR, "Hair color", "The hair color of a Person in the file", "hair:blonde"),
    FilterHelp(Field.EYES, "Eye color", "The eye color of a Person in the file", "eyes:brown"),
    FilterHelp(
        Field.ETHNICITY, "Ethnicity", "The ethnicity of a Person in the file", "ethnicity:asian"
    ),
    FilterHelp(
        Field.NATIONALITY,
        "Nationality",
        "The nationality of a Person in the file",
        "nationality:us",
    ),
    FilterHelp(Field.BREASTS, "Breast type", "Natural or enhanced", "breasts:natural"),
    FilterHelp(Field.HEIGHT, "Height", "The height of a Person in the file", "height:160-169"),
    FilterHelp(Field.AGE, "Age", "The age of a Person in the file", "age:27"),
    FilterHelp(
        Field.CAREER,
        "Career start",
        "The year a Person in the file started their career",
        "career:2015",
    ),
    # The one of these that answers yes or no rather than naming a value, because the column behind
    # it is a flag. Said as what somebody is looking for (files a creator is in) rather than as
    # the state of a column.
    FilterHelp(Field.PMV, "PMV creator", "Files with a PMV creator", "pmv:yes"),
)


def filters_matching(prefix: str) -> tuple[FilterHelp, ...]:
    """The filters worth offering for what has been typed so far."""
    wanted = prefix.strip().casefold()
    if not wanted:
        return FILTERS
    return tuple(
        entry
        for entry in FILTERS
        if entry.field.value.startswith(wanted)
        or entry.label.casefold().startswith(wanted)
        or any(old.startswith(wanted) for old, field in ALIASES.items() if field is entry.field)
    )
