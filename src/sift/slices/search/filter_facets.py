# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Mapping

from sift.kernel.access import (
    AllOf,
    AnyOf,
    ConstraintError,
    Not,
    Where,
    like_anywhere,
)
from sift.kernel.access import (
    Node as Constraint,
)
from sift.kernel.access.constraints import same_music_where
from sift.kernel.access.media_filters import Field
from sift.kernel.content import VerdictProduct
from sift.kernel.ids import is_id
from sift.kernel.ingress import ALLOWED_MEDIA
from sift.slices.search.filter_fields import (
    _NUMBER,
    ENTITY_FIELDS,
    MAX_NUMBER,
    MAX_TERMS,
    MAX_VALUE,
    Problem,
    Query,
    Term,
    Unreadable,
)
from sift.slices.search.filter_parse import filters_in
from sift.slices.search.filter_when import (
    _VIEWED_DONE,
    _VIEWED_STATES,
    Range,
    _flag,
    _instant,
    _length,
    _number,
    _range,
    _since,
    _stars,
    _times,
    _viewed,
)

_ORIENTATIONS = {
    "landscape": "landscape",
    "wide": "landscape",
    "horizontal": "landscape",
    "portrait": "portrait",
    "tall": "portrait",
    "vertical": "portrait",
    "square": "square",
}


_CREATED_WAYS = {
    "library": "library",
    "folder": "library",
    "download": "download",
    "downloaded": "download",
    "swap": "swap",
    "swapped": "swap",
    "compress": "compress",
    "compressed": "compress",
    "edit": "edit",
    "edited": "edit",
}


_ENRICHED_WAYS = {
    "stash": "enriched_stash",
    "stashbox": "enriched_stash",
    "stash-box": "enriched_stash",
    "stash_box": "enriched_stash",
    "faces": "enriched_faces",
    "face": "enriched_faces",
    "folder": "enriched_folder",
    "folders": "enriched_folder",
    "filename": "enriched_filename",
    "filenames": "enriched_filename",
    "watermark": "enriched_watermark",
    "watermarks": "enriched_watermark",
    "metadata": "enriched_metadata",
    "acoustid": "enriched_acoustid",
}


LEFT_OUT_WAYS: dict[str, VerdictProduct] = {
    "thumbnails": VerdictProduct.THUMBNAILS,
    "thumbnail": VerdictProduct.THUMBNAILS,
    "previews": VerdictProduct.PREVIEWS,
    "preview": VerdictProduct.PREVIEWS,
    "hover_previews": VerdictProduct.PREVIEWS,
    "sprites": VerdictProduct.SPRITES,
    "sprite": VerdictProduct.SPRITES,
    "scrubber_strips": VerdictProduct.SPRITES,
    "fingerprints": VerdictProduct.FINGERPRINTS,
    "fingerprint": VerdictProduct.FINGERPRINTS,
    "faces": VerdictProduct.FACES,
    "face": VerdictProduct.FACES,
    "meaning": VerdictProduct.MEANING,
    "watermarks": VerdictProduct.WATERMARKS,
    "watermark": VerdictProduct.WATERMARKS,
}


LEFT_OUT_PRODUCTS: tuple[VerdictProduct, ...] = tuple(dict.fromkeys(LEFT_OUT_WAYS.values()))


def _left_out_of(value: str) -> tuple[VerdictProduct, ...]:
    text = value.strip().lower().replace("-", "_")
    if text in _EITHER_WORDS or text in _UNSHARED_WORDS:
        return LEFT_OUT_PRODUCTS
    if text in LEFT_OUT_WAYS:
        return (LEFT_OUT_WAYS[text],)
    raise Unreadable(
        "use thumbnails, previews, sprites, fingerprints, faces, meaning or watermarks"
    )


def _left_out(value: str) -> Constraint:
    each = tuple(Where("left_out", (product.value,)) for product in _left_out_of(value))
    text = value.strip().lower()
    if text in _EITHER_WORDS:
        return AnyOf(each)
    if text in _UNSHARED_WORDS:
        return AllOf(tuple(Not(one) for one in each))
    return each[0]


def left_out_products(query: Query) -> tuple[str, ...]:
    named: set[VerdictProduct] = set()
    for leaf in query.leaves():
        if isinstance(leaf, Term) and leaf.field is Field.LEFT_OUT:
            try:
                named.update(_left_out_of(leaf.value))
            except Unreadable:
                continue
    return tuple(product.value for product in LEFT_OUT_PRODUCTS if product in named)


_ENRICHMENT_BANDS = {
    "local": "local",
    "kept": "local",
    "keptlocal": "local",
    "kept-local": "local",
    "never": "never",
    "none": "never",
    "today": "today",
    "day": "today",
    "week": "week",
    "month": "month",
    "older": "older",
    "old": "older",
}


def _enrichment(value: str) -> Constraint:
    text = value.strip().lower()
    if text not in _ENRICHMENT_BANDS:
        raise Unreadable("use local, never, today, week, month or older")
    return Where("enrichment", (_ENRICHMENT_BANDS[text],))


def _orientation(value: str) -> Constraint:
    text = value.strip().lower()
    if text not in _ORIENTATIONS:
        raise Unreadable("use landscape, portrait or square")
    return Where("orientation", (_ORIENTATIONS[text],))


def _created(value: str) -> Constraint:
    text = value.strip().lower()
    if text not in _CREATED_WAYS:
        raise Unreadable("use library, download, swap, compress or edit")
    return Where("created", (_CREATED_WAYS[text],))


def _enriched(value: str) -> Constraint:
    text = value.strip().lower()
    every = (
        Where("enriched_stash"),
        Where("enriched_faces"),
        Where("enriched_folder"),
        Where("enriched_filename"),
        Where("enriched_watermark"),
        Where("enriched_metadata"),
        Where("enriched_acoustid"),
    )
    if text in _EITHER_WORDS:
        return AnyOf(every)
    if text in _UNSHARED_WORDS:
        return AllOf(tuple(Not(one) for one in every))
    if text in _ENRICHED_WAYS:
        return Where(_ENRICHED_WAYS[text])
    if _looks_like_a_box(text):
        return Where("enriched_box", (text,))
    raise Unreadable(
        "use a stash-box's name, or faces, folder, filename, watermark, metadata or acoustid"
    )


_BOX_WORD = re.compile(r"^[a-z0-9]{2,40}$")


def _looks_like_a_box(text: str) -> bool:
    return bool(_BOX_WORD.match(text))


_PERSON_WORDS: dict[Field, str] = {
    Field.GENDER: "gender",
    Field.HAIR: "hair",
    Field.EYES: "eyes",
    Field.ETHNICITY: "ethnicity",
    Field.NATIONALITY: "nationality",
    Field.BREASTS: "breasts",
}


_YEAR = re.compile(r"^\d{4}$")


_BAND = re.compile(r"^(?:<\d+|\d+\+|\d+-\d+)$")


def _year(value: str) -> str:
    text = value.strip()
    if not _YEAR.match(text):
        raise Unreadable("use a four-digit year, like 2024")
    return text


_OLDEST = 120


def _age_span(value: str) -> tuple[int, int]:
    text = value.strip()
    if not text.isdecimal():
        text = _band(text)
    if text.isdecimal():
        return int(text), int(text)
    if text.endswith("+"):
        return int(text[:-1]), _OLDEST
    if text.startswith("<"):
        return 0, int(text[1:]) - 1
    low, high = text.split("-")
    return int(low), int(high)


def _band(value: str) -> str:
    text = value.strip()
    if not _BAND.match(text):
        raise Unreadable("use a range like 160-169, 200+ or <150")
    return text


_SHARED_WORDS = frozenset({"shared", "share"})


_RESTRICTED_WORDS = frozenset({"restricted", "restrict"})


_UNSHARED_WORDS = frozenset({"none", "no", "private", "neither"})


_EITHER_WORDS = frozenset({"any", "yes", "either"})


def _sharing(value: str) -> Constraint:
    text = value.strip().lower()
    shared = Where("shared")
    restricted = Where("restricted")
    if text in _SHARED_WORDS:
        return shared
    if text in _RESTRICTED_WORDS:
        return restricted
    if text in _UNSHARED_WORDS:
        return AllOf((Not(shared), Not(restricted)))
    if text in _EITHER_WORDS:
        return AnyOf((shared, restricted))
    raise Unreadable("use shared, restricted, any or none")


_MEDIA_KINDS = ("video", "image", "gif")


def _media_type(value: str) -> str:
    text = value.strip().lower()
    aliases = {"photo": "image", "picture": "image", "clip": "video", "movie": "video"}
    text = aliases.get(text, text)
    if text not in _MEDIA_KINDS:
        raise Unreadable("use video, image or gif")
    return text


_RESOLUTIONS = {
    "8k": 4320,
    "4k": 2160,
    "uhd": 2160,
    "2k": 1440,
    "1440p": 1440,
    "1080p": 1080,
    "fhd": 1080,
    "hd": 720,
    "720p": 720,
    "480p": 480,
    "360p": 360,
    "sd": 480,
}


_SIZE_UNITS = {"b": 1, "kb": 1000, "mb": 1000**2, "gb": 1000**3, "tb": 1000**4}


_SIZE = re.compile(r"^(\d+(?:\.\d+)?)\s*([kmgt]?b)$")


_NO_AUDIO = frozenset({"none", "no", "silent"})


def _pixels(value: str) -> int:
    text = value.strip().lower()
    named = _RESOLUTIONS.get(text)
    if named is not None:
        return named
    if not _NUMBER.match(text):
        raise Unreadable("use a size like 1080p, or a number of pixels")
    return _number(text)


def _resolution(value: str) -> tuple[int, int]:
    edge = _pixels(value)
    return edge, edge


def _resolution_band(value: str) -> tuple[int, int]:
    text = value.strip().lower()
    named = _RESOLUTIONS.get(text)
    if named is None:
        return _resolution(value)
    sizes = sorted(set(_RESOLUTIONS.values()))
    above = [size for size in sizes if size > named]
    low = 0 if named == sizes[0] else named
    return low, (above[0] - 1 if above else MAX_NUMBER)


def _bytes(value: str) -> int:
    text = value.strip().lower()
    if _NUMBER.match(text):
        return _number(text)
    found = _SIZE.match(text)
    if found is None:
        raise Unreadable("use a size like 500mb or 1.5gb")
    amount = float(found.group(1))
    scaled = int(amount * _SIZE_UNITS[found.group(2)])
    if scaled > MAX_NUMBER:
        raise Unreadable("no file is that big")
    return scaled


def _size(value: str) -> tuple[int, int]:
    edge = _bytes(value)
    return edge, edge


def _size_band(value: str) -> tuple[int, int]:
    text = value.strip().lower()
    found = _SIZE.match(text)
    if found is None:
        return _size(value)
    step = _SIZE_UNITS[found.group(2)]
    low = _bytes(text)
    return low, low + step - 1


def _codec(value: str) -> str:
    text = value.strip().lower()
    aliases = {
        "h.264": "h264",
        "avc": "h264",
        "x264": "h264",
        "h.265": "hevc",
        "h265": "hevc",
        "x265": "hevc",
        "av-1": "av1",
        "vp-9": "vp9",
    }
    if not text:
        raise Unreadable("use a codec, like h264 or hevc")
    return aliases.get(text, text)


_HELD_AS = {
    extension.lstrip("."): one.name
    for one in reversed(ALLOWED_MEDIA)
    for extension in one.extensions
    if extension.lstrip(".") not in {held.name for held in ALLOWED_MEDIA}
}


def _container(value: str) -> str:
    text = value.strip().lower().lstrip(".")
    if not text:
        raise Unreadable("use a file type, like mp4")
    return _HELD_AS.get(text, text)


def _first_spellings(words: Mapping[str, object]) -> tuple[str, ...]:
    first: dict[object, str] = {}
    for word, meaning in words.items():
        first.setdefault(meaning, word)
    return tuple(first.values())


OFFERED_VALUES: dict[Field, tuple[str, ...]] = {
    Field.MEDIA: _MEDIA_KINDS,
    Field.ORIENTATION: _first_spellings(_ORIENTATIONS),
    Field.FAV: ("yes", "no"),
    Field.PMV: ("yes", "no"),
    Field.LOOPS: ("any", "none"),
    Field.VIEWED: (*_first_spellings(_VIEWED_STATES), *_VIEWED_DONE, "none"),
    Field.SHARING: ("shared", "restricted", "none", "any"),
    Field.ENRICHED: _first_spellings(_ENRICHED_WAYS),
    Field.CREATED: _first_spellings(_CREATED_WAYS),
    Field.ENRICHMENT: _first_spellings(_ENRICHMENT_BANDS),
    Field.LEFT_OUT: _first_spellings(LEFT_OUT_WAYS),
}


SUGGESTED_FIELDS = ENTITY_FIELDS | frozenset(OFFERED_VALUES)


def problems_in(query: Query, *, now: int) -> list[Problem]:
    if filters_in(query) > MAX_TERMS:
        return [
            Problem(
                field="",
                value="",
                reason=f"You can use up to {MAX_TERMS} filters at the same time. Remove some and search"
                " again.",
                kind="too_many",
            )
        ]
    found: list[Problem] = [*query.unread]
    for leaf in query.leaves():
        if isinstance(leaf, Term) and len(leaf.value) > MAX_VALUE:
            why = f"the value is longer than {MAX_VALUE} characters"
            found.append(Problem(field=leaf.field.value, value=leaf.value, reason=why))
            continue
        if not isinstance(leaf, Term) or leaf.field in ENTITY_FIELDS:
            continue
        try:
            _scalar(leaf, now=now)
        except Unreadable as why:
            found.append(Problem(field=leaf.field.value, value=leaf.value, reason=str(why)))
    return found


def scalar(term: Term, *, now: int) -> Constraint:
    try:
        return _scalar(term, now=now)
    except Unreadable:
        return AnyOf()


def _scalar(term: Term, *, now: int) -> Constraint:
    for family in (_file_scalar, _mark_scalar, _person_scalar):
        found = family(term)
        if found is not None:
            return found
    if term.field is Field.RATING:
        return _between("rating_min", "rating_max", _range(term.value, _stars))
    if term.field is Field.O_COUNT:
        return _between("o_count_min", "o_count_max", _range(term.value, _times))
    if term.field is Field.DURATION:
        return _between("duration_min", "duration_max", _range(term.value, _length))
    return _between(
        "added_from",
        "added_to",
        _range(
            term.value,
            lambda value: _instant(value, now),
            lambda value: _since(value, now),
        ),
    )


def _file_scalar(term: Term) -> Constraint | None:
    if term.field is Field.MEDIA:
        return Where("media_type", (_media_type(term.value),))
    if term.field is Field.FILETYPE:
        return Where("container", (_container(term.value),))
    if term.field is Field.VCODEC:
        return Where("vcodec", (_codec(term.value),))
    if term.field is Field.ACODEC:
        if term.value.strip().lower() in _NO_AUDIO:
            return Not(Where("has_audio"))
        return Where("acodec", (_codec(term.value),))
    return _named_or_measured(term)


def _named_or_measured(term: Term) -> Constraint | None:
    if term.field is Field.TITLE:
        return Where("title", (like_anywhere(term.value.strip()),))
    if term.field is Field.MUSIC:
        return Where("music", (like_anywhere(term.value.strip()),))
    if term.field is Field.FILENAME:
        pattern = like_anywhere(term.value.strip())
        return Where("filename", (pattern, pattern))
    if term.field is Field.RESOLUTION:
        return _between(
            "height_min", "height_max", _range(term.value, _resolution, _resolution_band)
        )
    if term.field is Field.SIZE:
        return _between("size_min", "size_max", _range(term.value, _size, _size_band))
    return None


def _mark_scalar(term: Term) -> Constraint | None:
    if term.field is Field.VIEWED:
        return _viewed(term.value)
    if term.field is Field.FAV:
        favorite = Where("favorite")
        return favorite if _flag(term.value) else Not(favorite)
    if term.field is Field.PMV:
        creator = Where("pmv_creator")
        return creator if _flag(term.value) else Not(creator)
    if term.field is Field.SHARING:
        return _sharing(term.value)
    if term.field is Field.ORIENTATION:
        return _orientation(term.value)
    if term.field is Field.ENRICHED:
        return _enriched(term.value)
    if term.field is Field.CREATED:
        return _created(term.value)
    if term.field is Field.ENRICHMENT:
        return _enrichment(term.value)
    if term.field is Field.LEFT_OUT:
        return _left_out(term.value)
    return None


def _person_scalar(term: Term) -> Constraint | None:
    if term.field in _PERSON_WORDS:
        return Where(_PERSON_WORDS[term.field], (term.value.strip(),))
    if term.field is Field.HEIGHT:
        return Where("height", (_band(term.value),))
    if term.field is Field.AGE:
        return Where("age", _age_span(term.value))
    if term.field is Field.CAREER:
        return Where("career", (_year(term.value),))
    if term.field is Field.USERNAMES:
        return Where("username_named", (term.value.strip(),))
    if term.field is Field.ARTISTS:
        return Where("artist_named", (term.value.strip(),))
    if term.field is Field.RELEASED:
        return Where("released", (_year(term.value),))
    if term.field is Field.NETWORK:
        return Where("sites", (term.value.strip(),))
    return _by_id(term)


def _by_id(term: Term) -> Constraint | None:
    if term.field is Field.SAME_MUSIC:
        try:
            return same_music_where(term.value)
        except ConstraintError as refused:
            raise Unreadable(str(refused)) from refused
    if term.field is Field.UNNAMED_FACE:
        if not is_id(term.value.strip()):
            raise Unreadable("unnamed_face takes the ID of one person")
        return Where("unnamed_face", (term.value.strip(),))
    if term.field is Field.LIKE:
        if not is_id(term.value.strip()):
            raise Unreadable("like takes the ID of one file")
        return Where("assets", ())
    return None


def _between(low: str, high: str, span: Range) -> Constraint:
    ends: list[Constraint] = []
    if span.low is not None:
        ends.append(Where(low, (span.low,)))
    if span.high is not None:
        ends.append(Where(high, (span.high,)))
    if not ends:
        return AnyOf()
    if len(ends) == 1:
        return ends[0]
    return AllOf(tuple(ends))


def _folded(name: str) -> str:
    return name.strip().casefold()


def _ids_among(values: list[str]) -> list[str]:
    return sorted({value.strip() for value in values if is_id(value.strip())})


CANDIDATES = 200


CANDIDATE_CEILING = 500


CANDIDATE_STEP = 4


def _cut_down(reached: int, offered: int) -> bool:
    return reached * 2 < offered
