# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict
from typing import Any

from sift.kernel.access import Viewer
from sift.kernel.access.history_names import tunnel_ids, tunnels_said_in
from sift.kernel.audience import EVERY_ADMIN, NOBODY, Audience
from sift.kernel.changes import About, announce_now, telling
from sift.kernel.db import Database, point_read
from sift.kernel.jobs.switchboard import one_reading_now
from sift.kernel.ledger import Actor, Reversal, record_event
from sift.kernel.log import get_logger
from sift.kernel.measured import Automatic
from sift.kernel.settings_registry import (
    SECTIONS,
    Scope,
    Setting,
    SettingError,
    get_registered,
    get_retired,
    registered_settings,
    retired_settings,
)
from sift.kernel.told_outside import folder_by_name
from sift.kernel.tunnels.store import tunnels_said
from sift.kernel.vocabulary import Subject
from sift.kernel.wiring import Part
from sift.slices.settings_hub.defaults import tell_changed_defaults
from sift.slices.settings_hub.seen import SEEN_KEYS

log = get_logger(__name__)


class UnknownSetting(SettingError):
    status = 400


class ScopeForbidden(SettingError):
    status = 403


MAX_INTERFACE_VALUE = 512

_INTERFACE_VALUE = re.compile(r"\A[A-Za-z0-9._-]{1,40}(?:,[A-Za-z0-9._-]{1,40})*\Z")

FREQUENT_KINDS: tuple[str, ...] = ("collection", "photo_set", "person", "site", "tag", "song")

FREQUENT_KEPT = 50

FILTER_WALLS: tuple[str, ...] = (
    "asset",
    "person",
    "site",
    "tag",
    "collection",
    "photo_set",
    "song",
    "download",
)

MAX_PICK_NAME = 200
MAX_PICKED_VALUE = 4096

_PICK_ID = re.compile(r"\A[A-Za-z0-9_-]{1,64}\Z")


def _token_list(value: str) -> bool:
    return len(value) <= MAX_INTERFACE_VALUE and _INTERFACE_VALUE.fullmatch(value) is not None


def _skipped(value: str) -> bool:
    return value == "skip"


def _open_or_shut(value: str) -> bool:
    return value in {"open", "shut"}


def _on_or_off(value: str) -> bool:
    return value in {"on", "off"}


def _left_or_right(value: str) -> bool:
    return value in {"left", "right"}


def _except_or_only(value: str) -> bool:
    return value in {"except", "only"}


def _picked_list(value: str) -> bool:
    if len(value) > MAX_PICKED_VALUE:
        return False
    try:
        read = json.loads(value)
    except ValueError:
        return False
    if not isinstance(read, list) or len(read) > FREQUENT_KEPT:
        return False
    for one in read:
        if not isinstance(one, dict) or set(one) - {"id", "name", "used"}:
            return False
        found = one.get("id")
        if not isinstance(found, str) or _PICK_ID.fullmatch(found) is None:
            return False
        name = one.get("name", "")
        if not isinstance(name, str) or len(name) > MAX_PICK_NAME:
            return False
        used = one.get("used", 1)
        if not isinstance(used, int) or isinstance(used, bool) or used < 1:
            return False
    return True


INTERFACE_KEYS: dict[str, Callable[[str], bool]] = {
    "rail.order": _token_list,
    "rail.hidden": _token_list,
    "recent.folders": _token_list,
    "confirm.chip_remove": _skipped,
    "confirm.face_removal": _skipped,
    "popout.expanded": _open_or_shut,
    "popout.leave_to_mini": _on_or_off,
    "faces.export_way": _except_or_only,
    "theater.audio_side": _left_or_right,
    **{f"frequent.{kind}": _picked_list for kind in FREQUENT_KINDS},
    "filters.pinned": _token_list,
    **{f"filters.pinned.{wall}": _token_list for wall in FILTER_WALLS},
    **SEEN_KEYS,
}

_GET_USER = point_read(
    "settings.user_value", "SELECT value FROM user_settings WHERE user_id = ? AND key = ?"
)
_GET_APP = point_read("settings.app_value", "SELECT value FROM app_settings WHERE key = ?")
_ALL_USER = "SELECT key, value FROM user_settings WHERE user_id = ?"
_ALL_APP = "SELECT key, value FROM app_settings"

_SET_USER = (
    "INSERT INTO user_settings (user_id, key, value) VALUES (?, ?, ?) "
    "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value"
)
_SET_APP = (
    "INSERT INTO app_settings (key, value) VALUES (?, ?) "
    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
)

_ALL_INTERFACE = "SELECT key, value FROM interface_state WHERE user_id = ?"
_SET_INTERFACE = (
    "INSERT INTO interface_state (user_id, key, value) VALUES (?, ?, ?) "
    "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value"
)
_CLEAR_INTERFACE = "DELETE FROM interface_state WHERE user_id = ? AND key = ?"


ReadsAutomatic = Callable[[Mapping[str, Any]], Awaitable[Mapping[str, Automatic]]]


class SettingsService:
    def __init__(self, database: Database) -> None:
        self._db = database
        self._checks: dict[str, Callable[[Any], Awaitable[str | None]]] = {}
        self._automatic: ReadsAutomatic | None = None
        self._user_values: dict[tuple[str, str], str | None] = {}
        self._user_saves = 0

    def check_with(self, key: str, check: Callable[[Any], Awaitable[str | None]]) -> None:
        self._checks[key] = check

    def says_automatic_with(self, reader: ReadsAutomatic) -> None:
        self._automatic = reader

    async def get_user(self, user_id: str, key: str) -> Any:
        retired = get_retired(key)
        if retired is not None:
            return retired.read(tuple([await self.get_user(user_id, one) for one in retired.into]))
        setting = self._require(key, Scope.USER)
        stored = await self._stored_user(user_id, key)
        return self._decode(setting, stored) if stored is not None else setting.default

    async def _stored_user(self, user_id: str, key: str) -> str | None:
        held = (user_id, key)
        if held in self._user_values:
            return self._user_values[held]
        saves = self._user_saves
        row = await self._db.fetch_one(_GET_USER, held)
        stored = None if row is None else str(row["value"])
        if saves == self._user_saves:
            self._user_values[held] = stored
        return stored

    def _forget_user_values(self) -> None:
        self._user_saves += 1
        self._user_values.clear()

    async def get_app(self, key: str) -> Any:
        retired = get_retired(key)
        if retired is not None:
            return retired.read(tuple([await self.get_app(one) for one in retired.into]))
        setting = self._require(key, Scope.APP)
        stored = await self._stored_app(key)
        return self._decode(setting, stored) if stored is not None else setting.default

    async def app_is_stored(self, key: str) -> bool:
        retired = get_retired(key)
        if retired is not None:
            return any([await self.app_is_stored(one) for one in retired.into])
        self._require(key, Scope.APP)
        return await self._stored_app(key) is not None

    async def _stored_app(self, key: str) -> str | None:
        reading = one_reading_now()
        if reading is None:
            row = await self._db.fetch_one(_GET_APP, (key,))
            return None if row is None else str(row["value"])
        if reading.values is None:
            rows = await self._db.fetch_all(_ALL_APP)
            reading.values = {str(row["key"]): str(row["value"]) for row in rows}
        return reading.values.get(key)

    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None:
        planned = await self._planned(viewer, updates)

        told = NOBODY
        if any(setting.scope is Scope.USER for setting, _ in planned):
            told |= Audience.of_user(viewer.id)
        if any(setting.scope is Scope.APP for setting, _ in planned):
            told = told.widened_to_admins()
        was = {
            setting.key: json.dumps(
                await (
                    self.get_user(viewer.id, setting.key)
                    if setting.scope is Scope.USER
                    else self.get_app(setting.key)
                )
            )
            for setting, _ in planned
        }
        async with telling(self._db, told, About.SETTINGS) as connection:
            for setting, encoded in planned:
                if setting.scope is Scope.USER:
                    await connection.execute(_SET_USER, (viewer.id, setting.key, encoded))
                else:
                    await connection.execute(_SET_APP, (setting.key, encoded))
                if was.get(setting.key) == encoded:
                    continue
                payload: dict[str, object] = {
                    "key": setting.key,
                    "before": was.get(setting.key),
                    "after": encoded,
                }
                if setting.names_a_tunnel:
                    payload = tunnels_said_in(
                        payload, await tunnels_said(connection, tunnel_ids(payload))
                    )
                await record_event(
                    connection,
                    actor=Actor.user(viewer.id),
                    verb="edited",
                    subject=Subject(kind="setting", id=setting.key, name=setting.label),
                    payload=json.dumps(payload),
                )
        self._forget_user_values()

        if any(setting.changes_visibility for setting, _ in planned):
            announce_now(Audience.of_user(viewer.id), About.LIBRARY)

        log.info(
            "settings.updated",
            user_id=viewer.id,
            keys=sorted(setting.key for setting, _ in planned),
        )

    async def tell_changed_defaults(self, running: str) -> int:
        return await tell_changed_defaults(self._db, running)

    async def apply_as_sift(
        self,
        updates: dict[str, Any],
        *,
        via: str,
        queue: str,
        title: str,
        detail: str,
    ) -> str | None:
        planned = await self._planned(None, updates)
        was = {setting.key: json.dumps(await self.get_app(setting.key)) for setting, _ in planned}
        moving = [(setting, encoded) for setting, encoded in planned if was[setting.key] != encoded]
        if not moving:
            return None
        changes = [
            {
                "key": setting.key,
                "label": setting.label,
                "before": was[setting.key],
                "after": encoded,
            }
            for setting, encoded in moving
        ]
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            for setting, encoded in moving:
                await connection.execute(_SET_APP, (setting.key, encoded))
            receipt = await record_event(
                connection,
                actor=Actor.sift(via),
                verb="edited",
                subject=[
                    Subject(kind="setting", id=setting.key, name=setting.label)
                    for setting, _ in moving
                ],
                payload=json.dumps({"changes": changes}),
                receipt=Reversal(queue=queue, title=title, detail=detail),
            )
        log.info("settings.updated_by_sift", via=via, keys=sorted(one["key"] for one in changes))
        return receipt

    async def _planned(
        self, viewer: Viewer | None, updates: dict[str, Any]
    ) -> list[tuple[Setting, str]]:
        if viewer is None:
            if any(get_retired(key) is not None for key in updates):
                raise UnknownSetting("Sift writes settings by their current keys only")
            resolved = dict(updates)
        else:
            resolved = await self._successors(viewer, updates)
        planned: list[tuple[Setting, str]] = []
        for key, value in resolved.items():
            setting = self._require(key)
            if viewer is None and setting.scope is not Scope.APP:
                raise ScopeForbidden(f"{key!r} is a personal setting, and only its user sets it")
            if viewer is not None and setting.scope is Scope.APP and not viewer.is_admin:
                raise ScopeForbidden(f"Only admins can change {key!r}.")
            if viewer is not None and setting.admins_only and not viewer.is_admin:
                raise ScopeForbidden(f"Only admins can change {key!r}.")
            normalized = setting.validate(value)
            refused = (
                await asyncio.to_thread(setting.refuse, normalized)
                if setting.refuse is not None
                else None
            )
            if refused is None and (check := self._checks.get(key)) is not None:
                refused = await check(normalized)
            if refused is not None:
                raise SettingError(refused)
            planned.append((setting, json.dumps(normalized)))
        return planned

    async def interface(self, viewer: Viewer) -> dict[str, str]:
        rows = await self._db.fetch_all(_ALL_INTERFACE, (viewer.id,))
        return {str(row["key"]): str(row["value"]) for row in rows}

    async def arrange(self, viewer: Viewer, updates: dict[str, str | None]) -> None:
        planned: list[tuple[str, str | None]] = []
        for key, value in updates.items():
            holds = INTERFACE_KEYS.get(key)
            if holds is None:
                raise UnknownSetting(f"no interface state named {key!r}")
            if value is None or value == "":
                planned.append((key, None))
                continue
            if not holds(value):
                raise SettingError(f"{key!r} can't hold that value.")
            planned.append((key, value))

        async with telling(self._db, Audience.of_user(viewer.id), About.SETTINGS) as connection:
            for key, value in planned:
                if value is None:
                    await connection.execute(_CLEAR_INTERFACE, (viewer.id, key))
                else:
                    await connection.execute(_SET_INTERFACE, (viewer.id, key, value))

        log.info("interface.arranged", user_id=viewer.id, keys=sorted(key for key, _ in planned))

    async def effective(self, viewer: Viewer) -> dict[str, Any]:
        registry = registered_settings()
        user_overrides = await self._overrides(_ALL_USER, (viewer.id,))
        app_overrides = await self._overrides(_ALL_APP, ()) if viewer.is_admin else {}

        sections: dict[str, list[dict[str, Any]]] = {name: [] for name in SECTIONS}
        for setting in registry.values():
            if (setting.scope is Scope.APP or setting.admins_only) and not viewer.is_admin:
                continue
            overrides = app_overrides if setting.scope is Scope.APP else user_overrides
            raw = overrides.get(setting.key)
            value = self._decode(setting, raw) if raw is not None else setting.default
            entry = setting.metadata()
            entry["value"] = folder_by_name(value) if setting.names_a_folder else value
            sections[setting.section].append(entry)
        if self._automatic is not None and viewer.is_admin:
            entries_by_key = {one["key"]: one for listed in sections.values() for one in listed}
            values = {key: one["value"] for key, one in entries_by_key.items()}
            for key, automatic in (await self._automatic(values)).items():
                entries_by_key[key]["automatic"] = asdict(automatic)

        for entries in sections.values():
            entries.sort(key=lambda entry: entry["key"])

        retired = {key: list(one.into) for key, one in sorted(retired_settings().items())}
        return {
            "sections": [{"name": name, "settings": sections[name]} for name in SECTIONS],
            "retired": retired,
        }

    async def _successors(self, viewer: Viewer, updates: dict[str, Any]) -> dict[str, Any]:
        plain = {key: value for key, value in updates.items() if get_retired(key) is None}
        for key, value in updates.items():
            retired = get_retired(key)
            if retired is None:
                continue
            current: list[Any] = []
            for one in retired.into:
                declared = self._require(one)
                current.append(
                    await self.get_user(viewer.id, one)
                    if declared.scope is Scope.USER
                    else await self.get_app(one)
                )
            for one, new in zip(retired.into, retired.write(value, tuple(current)), strict=True):
                plain.setdefault(one, new)
        return plain

    def _require(self, key: str, expected: Scope | None = None) -> Setting:
        setting = get_registered(key)
        if setting is None:
            raise UnknownSetting(f"no setting named {key!r}")
        if expected is not None and setting.scope is not expected:
            other = "global" if expected is Scope.USER else "per-user"
            raise ScopeForbidden(f"{key!r} is a {other} setting")
        return setting

    async def _overrides(self, sql: str, params: tuple[Any, ...]) -> dict[str, str]:
        rows = await self._db.fetch_all(sql, params)
        return {str(row["key"]): str(row["value"]) for row in rows}

    def _decode(self, setting: Setting, raw: str) -> Any:
        try:
            value = json.loads(raw)
            return setting.validate(value)
        except (json.JSONDecodeError, SettingError):
            log.warning("settings.stored_value_invalid", key=setting.key)
            return setting.default


SERVICE: Part[SettingsService] = Part("settings_hub")
