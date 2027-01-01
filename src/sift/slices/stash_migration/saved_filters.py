# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import unquote

from sift.slices.stash_migration.reader import SavedFilter, stars

_MEDIA = {"SCENES": "video", "IMAGES": "image"}

PICTURES_SUFFIX = " (pictures)"

_NAMED = {"tags": "tags", "performers": "people", "studios": "sites"}


@dataclass(frozen=True)
class Translated:
    name: str
    query: str = ""
    why: str = ""


def _quoted(name: str) -> str:
    return '"' + name.replace('"', "'") + '"'


class _Untranslatable(Exception):
    pass


def _items(value: object) -> tuple[list[object], list[object], int]:
    if isinstance(value, list):
        return list(value), [], 0
    if not isinstance(value, Mapping):
        return [], [], 0
    items = value.get("items") or []
    excluded = value.get("excluded") or []
    depth = value.get("depth") or 0
    return (
        list(items) if isinstance(items, list) else [],
        list(excluded) if isinstance(excluded, list) else [],
        int(depth) if isinstance(depth, int) else 0,
    )


def _id_of(item: object) -> int | None:
    raw = item.get("id") if isinstance(item, Mapping) else item
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return None


def _label_of(item: object) -> str:
    return unquote(str(item.get("label") or "")) if isinstance(item, Mapping) else ""


def _named(
    field: str, criterion: Mapping[str, object], names: Callable[[int], str | None]
) -> list[str]:
    word = _NAMED[field]
    modifier = str(criterion.get("modifier") or "")
    if modifier == "IS_NULL":
        return [f"-{word}"]
    if modifier == "NOT_NULL":
        return [f"{word}:any"]
    chosen, excluded, depth = _items(criterion.get("value"))
    if depth != 0:
        raise _Untranslatable(f"{field} including those under them")

    def spelled(item: object) -> str:
        found = _id_of(item)
        name = names(found) if found is not None else None
        name = name or _label_of(item)
        if not name:
            raise _Untranslatable(f"{field} Sift can't name")
        return _quoted(name)

    tokens: list[str] = []
    if chosen:
        values = [spelled(one) for one in chosen]
        if modifier == "INCLUDES":
            tokens.append(f"{word}:" + "|".join(values))
        elif modifier == "INCLUDES_ALL":
            tokens.append(f"{word}:" + ",".join(values))
        elif modifier == "EXCLUDES":
            tokens += [f"-{word}:{one}" for one in values]
        else:
            raise _Untranslatable(f"{field} {modifier.lower()}")
    tokens += [f"-{word}:{spelled(one)}" for one in excluded]
    return tokens


def _number(value: object, key: str) -> int | None:
    found = value.get(key) if isinstance(value, Mapping) else None
    try:
        return None if found is None else int(str(found))
    except ValueError:
        return None


def _scaled(field: str, criterion: Mapping[str, object]) -> list[str]:
    word, point = ("rating", stars) if field == "rating100" else ("o_count", lambda n: n)
    modifier = str(criterion.get("modifier") or "")
    if modifier == "IS_NULL":
        return [f"{word}:none"] if word == "rating" else [f"{word}:0"]
    if modifier == "NOT_NULL":
        return [f"-{word}:none"] if word == "rating" else [f"{word}:1+"]
    value = criterion.get("value")
    low, high = _number(value, "value"), _number(value, "value2")
    if low is None:
        raise _Untranslatable(f"{field} with no number")
    first = point(low)
    if modifier == "EQUALS":
        return [f"{word}:{first}"]
    if modifier == "NOT_EQUALS":
        return [f"-{word}:{first}"]
    if modifier == "GREATER_THAN":
        return [f"{word}:{point(low + 1)}+"]
    if modifier == "LESS_THAN":
        return [f"{word}:{point(low - 1)}-"]
    if modifier == "BETWEEN" and high is not None:
        return [f"{word}:{first}..{point(high)}"]
    raise _Untranslatable(f"{field} {modifier.lower()}")


def translate(
    one: SavedFilter,
    *,
    tag: Callable[[int], str | None],
    person: Callable[[int], str | None],
    site: Callable[[int], str | None],
) -> Translated:
    media = _MEDIA.get(one.mode)
    name = one.name + (PICTURES_SUFFIX if one.mode == "IMAGES" else "")
    if media is None:
        return Translated(name, why=f"a filter over {one.mode.lower() or 'another list'}")
    if not one.name:
        return Translated(name, why="a filter with no name")
    names = {"tags": tag, "performers": person, "studios": site}
    tokens = [f"media:{media}"]
    try:
        for field, criterion in sorted(one.criteria.items()):
            if not isinstance(criterion, Mapping):
                raise _Untranslatable(field)
            if field in _NAMED:
                tokens += _named(field, criterion, names[field])
            elif field in ("rating100", "o_counter"):
                tokens += _scaled(field, criterion)
            else:
                raise _Untranslatable(field)
    except _Untranslatable as missing:
        return Translated(name, why=str(missing))
    typed = str(one.find.get("q") or "").strip()
    if typed:
        tokens.append(typed)
    return Translated(name, query=" ".join(tokens))
