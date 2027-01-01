# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sift.kernel.refused import Answered
from sift.kernel.version import release_of

Validator = Callable[[Any], Any]

Refusal = Callable[[Any], str | None]


class Scope(StrEnum):
    USER = "user"
    APP = "app"


SECTIONS: tuple[str, ...] = (
    "Library",
    "Importing",
    "Editing",
    "Sites and Tunnels",
    "Downloads",
    "Playback",
    "Theater",
    "Identify",
    "Smart Search",
    "Watermarks",
    "Stash-boxes",
    "Music",
    "Performance",
    "Scheduled tasks",
    "Maintenance",
    "Logs",
    "Privacy and Security",
    "User Management",
    "Insights",
    "Appearance",
    "Backup",
    "Updates",
    "About",
)


class SettingError(Answered, ValueError):
    status = 422


class ReadBy(StrEnum):
    SERVER = "server"
    CLIENT = "client"


@dataclass(frozen=True, slots=True)
class Setting:
    key: str
    scope: Scope
    default: Any
    validate: Validator
    refuse: Refusal | None
    section: str
    label: str
    help: str
    disclosure: str | None = None
    choices: tuple[Any, ...] | None = None
    choice_labels: tuple[str, ...] | None = None
    choice_notes: tuple[str | None, ...] | None = None
    minimum: int | None = None
    maximum: int | None = None
    unit: str | None = None
    automatic_label: str | None = None
    read_by: ReadBy = None  # type: ignore[assignment]
    changes_visibility: bool = False
    default_since: str | None = None
    names_a_tunnel: bool = False
    names_a_folder: bool = False
    admins_only: bool = False

    def metadata(self) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "key": self.key,
            "scope": self.scope.value,
            "default": self.default,
            "section": self.section,
            "label": self.label,
            "help": self.help,
        }
        if self.disclosure is not None:
            meta["disclosure"] = self.disclosure
        if self.choices is not None:
            meta["choices"] = list(self.choices)
        if self.choice_labels is not None:
            meta["choice_labels"] = list(self.choice_labels)
        if self.choice_notes is not None:
            meta["choice_notes"] = list(self.choice_notes)
        if self.minimum is not None:
            meta["minimum"] = self.minimum
        if self.maximum is not None:
            meta["maximum"] = self.maximum
        if self.unit is not None:
            meta["unit"] = self.unit
        if self.automatic_label is not None:
            meta["automatic_label"] = self.automatic_label
        return meta


def _boolean_validator() -> Validator:
    def validate(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        raise SettingError("Choose on or off.")

    return validate


def _choice_validator(choices: Sequence[Any]) -> Validator:
    allowed = tuple(choices)

    def validate(value: Any) -> Any:
        if any(type(value) is type(choice) and value == choice for choice in allowed):
            return value
        raise SettingError(f"Choose one of these: {', '.join(str(choice) for choice in allowed)}.")

    return validate


def _integer_validator(minimum: int | None, maximum: int | None) -> Validator:
    def validate(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise SettingError("Enter a whole number.")
        if minimum is not None and value < minimum:
            raise SettingError(f"Enter {minimum} or more.")
        if maximum is not None and value > maximum:
            raise SettingError(f"Enter {maximum} or less.")
        return int(value)

    return validate


def _text_validator() -> Validator:
    def validate(value: Any) -> str:
        if isinstance(value, str):
            return value
        raise SettingError("Enter some text.")

    return validate


def _build_validator(
    default: Any,
    choices: Sequence[Any] | None,
    minimum: int | None,
    maximum: int | None,
) -> Validator:
    if choices is not None:
        return _choice_validator(choices)
    if isinstance(default, bool):
        return _boolean_validator()
    if isinstance(default, int):
        return _integer_validator(minimum, maximum)
    if isinstance(default, str):
        return _text_validator()
    raise SettingError(
        f"cannot infer how to validate a setting whose default is {type(default).__name__}; "
        "pass choices, a numeric default, a string default, or an explicit validator"
    )


_REGISTRY: dict[str, Setting] = {}


def _check_choices(
    key: str, choices: Sequence[Any] | None, choice_labels: Sequence[str] | None
) -> None:
    if choices is not None:
        if choice_labels is None:
            raise SettingError(f"setting {key!r} has choices and needs a name for each of them")
        if len(tuple(choice_labels)) != len(tuple(choices)):
            raise SettingError(
                f"setting {key!r} has {len(tuple(choices))} choices and "
                f"{len(tuple(choice_labels))} names for them"
            )
        if any(not one.strip() for one in choice_labels):
            raise SettingError(f"setting {key!r} has a choice with a blank name")
    elif choice_labels is not None:
        raise SettingError(f"Setting {key!r} names choices it doesn't have.")


def _aligned_notes(
    key: str, choices: Sequence[Any] | None, choice_notes: Mapping[Any, str] | None
) -> tuple[str | None, ...] | None:
    if choice_notes is None:
        return None
    if choices is None:
        raise SettingError(f"Setting {key!r} explains choices it doesn't have.")
    declared = tuple(choices)
    aligned: list[str | None] = [None] * len(declared)
    for named, note in choice_notes.items():
        at = next(
            (i for i, one in enumerate(declared) if type(named) is type(one) and named == one),
            None,
        )
        if at is None:
            raise SettingError(
                f"Setting {key!r} explains {named!r}, which isn't one of its choices."
            )
        if not note.strip():
            raise SettingError(f"Setting {key!r} has a blank note for {named!r}.")
        aligned[at] = note
    return tuple(aligned)


def register_setting(
    *,
    key: str,
    scope: str,
    default: Any,
    section: str,
    label: str,
    help: str,
    disclosure: str | None = None,
    choices: Sequence[Any] | None = None,
    choice_labels: Sequence[str] | None = None,
    choice_notes: Mapping[Any, str] | None = None,
    minimum: int | None = None,
    maximum: int | None = None,
    unit: str | None = None,
    automatic_label: str | None = None,
    validator: Validator | None = None,
    refuse: Refusal | None = None,
    read_by: ReadBy = ReadBy.SERVER,
    changes_visibility: bool = False,
    default_since: str | None = None,
    names_a_tunnel: bool = False,
    names_a_folder: bool = False,
    admins_only: bool = False,
) -> None:
    _check_unclaimed(key)
    try:
        resolved_scope = Scope(scope)
    except ValueError as exc:
        raise SettingError(
            f"setting {key!r} has scope {scope!r}; expected 'user' or 'app'"
        ) from exc

    if section not in SECTIONS:
        raise SettingError(
            f"Setting {key!r} names section {section!r}, which isn't one of {', '.join(SECTIONS)}."
        )
    if not label.strip():
        raise SettingError(f"setting {key!r} needs a label")
    if not help.strip():
        raise SettingError(f"setting {key!r} needs help text")

    _check_choices(key, choices, choice_labels)
    notes = _aligned_notes(key, choices, choice_notes)
    validate = validator or _build_validator(default, choices, minimum, maximum)

    try:
        validate(default)
    except SettingError as exc:
        raise SettingError(f"setting {key!r} has a default its validator rejects: {exc}") from exc

    _REGISTRY[key] = Setting(
        key=key,
        scope=resolved_scope,
        default=default,
        validate=validate,
        refuse=refuse,
        section=section,
        label=label,
        help=help,
        disclosure=disclosure,
        choices=tuple(choices) if choices is not None else None,
        choice_labels=tuple(choice_labels) if choice_labels is not None else None,
        choice_notes=notes,
        minimum=minimum,
        maximum=maximum,
        unit=unit,
        automatic_label=automatic_label,
        read_by=read_by,
        changes_visibility=changes_visibility,
        default_since=_a_release(key, default_since),
        names_a_tunnel=names_a_tunnel,
        names_a_folder=names_a_folder,
        admins_only=admins_only,
    )


def _check_unclaimed(key: str) -> None:
    if key in _REGISTRY:
        raise SettingError(f"setting {key!r} is registered twice")
    if key in _RETIRED:
        raise SettingError(
            f"Setting {key!r} was retired into {', '.join(_RETIRED[key].into)} and can't be "
            "declared again."
        )
    if key in _REMOVED:
        raise SettingError(f"Setting {key!r} was removed and can't be declared again.")


def _a_release(key: str, since: str | None) -> str | None:
    if since is not None and release_of(since) is None:
        raise SettingError(f"setting {key!r} says its default changed in {since!r}, not a release")
    return since


def registered_settings() -> dict[str, Setting]:
    return dict(_REGISTRY)


def get_registered(key: str) -> Setting | None:
    return _REGISTRY.get(key)


@dataclass(frozen=True, slots=True)
class Retired:
    key: str
    into: tuple[str, ...]
    read: Callable[[tuple[Any, ...]], Any]
    write: Callable[[Any, tuple[Any, ...]], tuple[Any, ...]]
    why: str
    folder_label: str | None = None
    folder_help: str | None = None


_RETIRED: dict[str, Retired] = {}


def retire_setting(
    key: str,
    *,
    into: Sequence[str],
    read: Callable[[tuple[Any, ...]], Any],
    write: Callable[[Any, tuple[Any, ...]], tuple[Any, ...]],
    why: str,
    folder_label: str | None = None,
    folder_help: str | None = None,
) -> None:
    targets = tuple(into)
    if key in _REGISTRY:
        raise SettingError(f"Setting {key!r} is still registered and can't be retired.")
    if key in _RETIRED:
        raise SettingError(f"setting {key!r} is retired twice")
    if not targets:
        raise SettingError(f"setting {key!r} is retired into nothing")
    if not why.strip():
        raise SettingError(f"setting {key!r} is retired without saying why")
    _RETIRED[key] = Retired(
        key=key,
        into=targets,
        read=read,
        write=write,
        why=why,
        folder_label=folder_label,
        folder_help=folder_help,
    )


def get_retired(key: str) -> Retired | None:
    return _RETIRED.get(key)


def retired_settings() -> dict[str, Retired]:
    return dict(_RETIRED)


@dataclass(frozen=True, slots=True)
class Removed:
    key: str
    label: str
    why: str


_REMOVED: dict[str, Removed] = {}


def remove_setting(key: str, *, label: str, why: str) -> None:
    if key in _REGISTRY or key in _RETIRED:
        raise SettingError(f"Setting {key!r} is still declared and can't be removed.")
    if key in _REMOVED:
        raise SettingError(f"setting {key!r} is removed twice")
    if not label.strip() or not why.strip():
        raise SettingError(f"setting {key!r} is removed without its label or without saying why")
    _REMOVED[key] = Removed(key=key, label=label, why=why)


def get_removed(key: str) -> Removed | None:
    return _REMOVED.get(key)


def label_of(key: str) -> str | None:
    setting = _REGISTRY.get(key)
    if setting is not None:
        return setting.label
    retired = _RETIRED.get(key)
    if retired is None:
        return None
    labels = [_REGISTRY[one].label for one in retired.into if one in _REGISTRY]
    if not labels:
        return None
    if len(labels) == 1:
        return labels[0]
    return f"{', '.join(labels[:-1])} and {labels[-1]}"


def folder_words_of(key: str) -> tuple[str | None, str | None]:
    retired = _RETIRED.get(key)
    if retired is not None and retired.folder_label is not None:
        return retired.folder_label, retired.folder_help
    return label_of(key), None
