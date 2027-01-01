# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from sift.kernel.text import clean_stored_text

PARSER_VERSION = 3


MAX_NAME = 60


MAX_WORDS = 4


_SEPARATORS = re.compile(r"[\s._\-]+")


_LONG_NUMBER = re.compile(r"^\d{6,}$")


_ID_LIKE = re.compile(r"^(?=.*\d)(?=.*[a-z])[a-z0-9]{6,}$", re.IGNORECASE)


_BRACKETED = re.compile(r"[\[\(\{][^\]\)\}]*[\]\)\}]")


_YEAR = re.compile(r"^(19|20)\d{2}$")


_DATE = re.compile(r"^(19|20)\d{2}([-_.]\d{1,2}){1,2}$")


_DAY_FIRST = re.compile(r"^\d{1,2}[-_.]\d{1,2}[-_.](19|20)?\d{2}$")


_RESOLUTION = re.compile(r"^\d{3,4}[pi]$|^\d{3,4}x\d{3,4}$")


_PART = re.compile(r"^(part|pt|vol|volume|disc|disk|cd|set)\.?\s*\d+$", re.IGNORECASE)


_ORDINAL = re.compile(r"^\d+(st|nd|rd|th)$")


_DATE_WORDS = frozenset(
    {
        "january", "february", "march", "april", "may", "june", "july",
        "august", "september", "october", "november", "december",
        "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "today", "yesterday", "week", "month", "year", "daily", "weekly", "monthly",
    }
)  # fmt: skip


_QUALITY_WORDS = frozenset(
    {
        "4k", "8k", "2k", "uhd", "fhd", "hd", "sd", "hq", "lq", "sq",
        "hdr", "sdr", "dv", "dolbyvision", "10bit", "8bit", "12bit",
        "web", "webdl", "dl", "webrip", "bluray", "brrip", "bdrip", "dvdrip", "hdtv", "hdrip",
        "remux", "proper", "repack", "rip", "raw", "source", "original", "upscaled",
        "fps", "30fps", "60fps", "120fps", "hfr",
    }
)  # fmt: skip


_CODEC_WORDS = frozenset(
    {
        "x264", "x265", "h264", "h265", "hevc", "avc", "av1", "vp9", "vp8", "xvid", "divx",
        "aac", "ac3", "eac3", "dts", "flac", "mp3", "opus", "vorbis", "pcm",
        "mp4", "mkv", "avi", "webm", "mov", "wmv", "flv", "m4v", "ts", "m2ts", "mpg", "mpeg",
        "jpg", "jpeg", "png", "webp", "heic", "avif", "bmp", "tiff", "tif",
        "zip", "rar", "7z", "tar", "gz", "part", "tmp", "temp",
    }
)  # fmt: skip


_PACK_WORDS = frozenset(
    {
        "mega", "megapack", "pack", "packs", "bundle", "archive", "archives",
        "siterip", "rip", "leak", "leaks", "leaked", "onlyfansleaks",
        "full", "complete", "ultimate", "premium", "exclusive", "vip", "free",
        "copy", "copies", "backup", "bak", "new", "old", "final", "latest", "updated",
        "collection", "collections", "compilation", "compilations",
    }
)  # fmt: skip


_ARTEFACT_WORDS = frozenset(
    {
        "vlcsnap", "vlc", "snapshot", "snapshots", "videocapture", "capture", "captures",
        "ssnaps", "snaps", "snap", "grab", "grabs", "frame", "frames", "still", "stills",
        "bookmarks", "bookmark", "export", "exports", "output", "untitled", "unnamed",
        "dash", "hls", "segment", "chunk", "part", "clip", "record", "recording",
        "creators", "creator", "models", "model", "library",
        "main", "independent", "personal", "general", "assorted", "various", "mixed", "everything",
    }
)  # fmt: skip


_GENERIC_WORDS = frozenset(
    {
        "downloads", "download", "downloaded", "temp", "tmp", "unsorted", "sorted",
        "misc", "miscellaneous", "other", "others", "random", "stuff", "things", "todo",
        "media", "files", "file", "content", "uploads", "upload", "saved", "save",
        "pics", "pictures", "photos", "photo", "images", "image", "img", "imgs",
        "videos", "video", "vids", "vid", "clips", "clip", "movies", "movie",
        "gifs", "gif", "webms", "shorts", "reels", "stories", "story", "posts", "post",
        "highlights", "screenshots", "screenshot", "screens", "wallpapers", "wallpaper",
        "favourites", "favorites", "favs", "faves", "best", "top", "hot", "sexy", "nsfw",
        "beach", "pool", "outdoors", "indoor", "selfies", "selfie", "solo", "duo",
        "sets", "shoots", "shoot", "gallery", "galleries", "album", "albums",
        "public", "private", "shared", "inbox", "outbox", "trash", "recycle",
    }
)  # fmt: skip


_NUMBER_WORDS = frozenset(
    {
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
        "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
        "hundred", "thousand",
        "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
        "tenth", "eleventh", "twelfth", "twentieth",
    }
)  # fmt: skip


_SOUND_WORDS = frozenset(
    {
        "silent", "silence", "mute", "muted", "noaudio", "nosound", "audio", "sound", "sounds",
        "music", "song", "songs", "track", "tracks", "soundtrack", "soundtracks",
    }
)  # fmt: skip


_SHELF_WORDS = frozenset(
    {
        "set", "sets", "folder", "folders", "collection", "collections", "compilation",
        "compilations", "series", "batch", "gallery", "galleries", "album", "albums",
        "pack", "packs", "megapack", "bundle", "bundles",
    }
)  # fmt: skip


STOP_WORDS: frozenset[str] = (
    _DATE_WORDS
    | _QUALITY_WORDS
    | _CODEC_WORDS
    | _PACK_WORDS
    | _GENERIC_WORDS
    | _ARTEFACT_WORDS
    | _NUMBER_WORDS
    | _SOUND_WORDS
    | _SHELF_WORDS
)


STOP_PHRASES: frozenset[str] = frozenset(
    {
        "new folder",
        "camera roll",
        "telegram desktop",
        "whatsapp images",
        "whatsapp video",
        "best of",
        "to sort",
        "not sorted",
        "my stuff",
        "untitled folder",
        "documents",
        "desktop",
        "home",
        "holiday",
        "holidays",
        "vacation",
        "vacations",
        "family",
        "friends",
        "work",
    }
)


KNOWN_SITES: frozenset[str] = frozenset(
    {
        "gallery-dl", "gallerydl", "cyberdrop-dl", "cyberdropdl", "yt-dlp", "ytdlp", "youtube-dl",
        "instagram", "ig", "tiktok", "twitter", "x", "reddit", "onlyfans", "fansly", "patreon",
        "youtube", "twitch", "snapchat", "facebook", "tumblr", "pinterest", "flickr", "vsco",
        "coomer", "kemono", "cyberdrop", "bunkr", "gofile", "mega", "erome", "redgifs", "imgur",
        "pornhub", "xhamster", "xvideos", "manyvids", "chaturbate", "stripchat", "myfreecams",
        "telegram", "discord", "mastodon", "bluesky", "threads", "weibo", "bilibili",
        "ssstik", "snaptik", "sssinstagram", "ssstwitter", "snapinsta", "saveinsta", "instasave",
        "storysaver", "bravedown", "fastdl", "savefrom", "igram", "tikmate", "musicaldown",
        "y2mate", "9xbuddy", "dlpanda", "snapsave", "downloadhelper", "savetweetvid", "twdown",
        "toolzin", "imginn", "picuki", "storiesig", "inflact", "cobalt",
    }
)  # fmt: skip


class Segment(StrEnum):
    JUNK = "junk"

    SITE = "site"

    WORD = "word"


@dataclass(frozen=True, slots=True)
class Reading:
    name: str = ""

    site: str = ""

    is_username: bool = False

    depth: int = -1


# quirk: Unicode has no decomposition for letters such as ae, o with stroke and thorn
_LATIN_STANDINS = {
    "\u00e6": "ae",
    "\u0153": "oe",
    "\u00f8": "o",
    "\u0142": "l",
    "\u0111": "d",
    "\u00f0": "d",
    "\u00fe": "th",
    "\u0127": "h",
    "\u0167": "t",
    "\u0131": "i",
    "\u014b": "ng",
}


def _without_latin_accents(decomposed: str) -> str:
    kept: list[str] = []
    latin_base = False
    for character in decomposed:
        if unicodedata.category(character).startswith("M"):
            if not latin_base:
                kept.append(character)
            continue
        latin_base = character.isascii()
        kept.append(character)
    return "".join(kept)


def fold(text: str) -> str:
    cleaned = clean_stored_text(text)
    if cleaned.isascii():
        return " ".join(re.sub(r"[^0-9a-z]+", " ", cleaned.casefold()).split())
    lowered = cleaned.casefold()
    expanded = "".join(_LATIN_STANDINS.get(character, character) for character in lowered)
    stripped = _without_latin_accents(unicodedata.normalize("NFKD", expanded))
    kept = "".join(
        character if character.isalnum() or unicodedata.category(character).startswith("M") else " "
        for character in stripped
    )
    return " ".join(unicodedata.normalize("NFC", kept).casefold().split())


def _is_noise_token(token: str) -> bool:
    if token in STOP_WORDS:
        return True
    if _YEAR.match(token) or _LONG_NUMBER.match(token):
        return True
    if _RESOLUTION.match(token) or _ORDINAL.match(token):
        return True
    return bool(_ID_LIKE.match(token))


def _written_words(text: str) -> list[tuple[str, str]]:
    if text.isascii():
        return [(word, word.casefold()) for word in re.findall(r"[0-9A-Za-z]+", text)]
    words: list[tuple[str, str]] = []
    current: list[str] = []
    for character in f"{text} ":
        if character.isalnum() or unicodedata.category(character).startswith("M"):
            current.append(character)
            continue
        if current:
            written = "".join(current)
            words.append((written, fold(written)))
            current = []
    return words


def _is_noise_word(folded: str) -> bool:
    return all(_is_noise_token(token) for token in folded.split())


def strip_noise(name: str) -> str:
    words = _written_words(_BRACKETED.sub(" ", clean_stored_text(name)))
    while words and _YEAR.match(words[0][1]):
        words = words[1:]
    for position, (_written, folded) in enumerate(words):
        if _YEAR.match(folded):
            words = words[:position]
            break
    kept = [word for word in words if not _is_noise_word(word[1])]
    without_sites = [word for word in kept if word[1] not in KNOWN_SITES]
    return " ".join(written for written, _folded in (without_sites or kept))


def is_date_like(name: str) -> bool:
    raw = clean_stored_text(name).strip()
    if _DATE.match(raw) or _DAY_FIRST.match(raw) or _YEAR.match(raw):
        return True
    folded = fold(raw)
    if not folded:
        return False
    tokens = folded.split()
    return all(token in _DATE_WORDS or token.isdecimal() for token in tokens)


def never_a_person(name: str) -> bool:
    return fold(strip_noise(name)) in STOP_PHRASES


def is_stop_folder(name: str) -> bool:
    folded = fold(_BRACKETED.sub(" ", clean_stored_text(name)))
    if not folded:
        return True
    if folded in STOP_PHRASES or never_a_person(name):
        return True
    if is_date_like(name):
        return True
    if _PART.match(folded):
        return True
    tokens = folded.split()
    return all(_is_noise_token(token) for token in tokens)


_SENTENCE_WORDS = frozenset(
    {
        "the", "a", "an", "of", "in", "on", "at", "to", "for", "with", "from", "into", "onto",
        "by", "as", "is", "was", "are", "were", "be", "been", "my", "your", "his", "her", "its",
        "our", "their", "that", "this", "these", "those", "who", "what", "when", "where", "why",
        "how", "need", "needs", "want", "wants", "get", "gets", "got", "all", "some", "any",
        "more", "less", "here", "there", "them", "they", "it", "so", "but", "or", "if", "then",
    }
)  # fmt: skip


def reads_like_a_name(name: str) -> bool:
    stripped = strip_noise(name)
    if not stripped or len(stripped) > MAX_NAME:
        return False
    tokens = fold(stripped).split()
    if not tokens or len(tokens) > MAX_WORDS:
        return False
    if all(token.isdecimal() for token in tokens):
        return False
    if len(tokens) == 1 and any(
        token in _SHELF_WORDS for token in fold(_BRACKETED.sub(" ", name)).split()
    ):
        return False
    if sum(1 for token in tokens if token in _SENTENCE_WORDS) > 1:
        return False
    return "and" not in tokens


def classify(name: str, *, sites: Iterable[str] = ()) -> Segment:
    if is_stop_folder(name):
        return Segment.JUNK
    folded = fold(name)
    known = {fold(site) for site in sites} | KNOWN_SITES
    if folded in known or folded.replace(" ", "") in known:
        return Segment.SITE
    if "." in name and folded.split() and folded.split()[0] in known:
        return Segment.SITE
    return Segment.WORD
