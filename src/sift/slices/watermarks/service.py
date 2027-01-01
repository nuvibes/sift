# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import Any, Protocol

from sift.kernel import media
from sift.kernel.access import Repository, Viewer, catalog
from sift.kernel.access.sites import host_key, keep_site_key_on, site_for_key_on
from sift.kernel.access.stamps import bump_stamps_for_object
from sift.kernel.access.viewer import ObjectType
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Lack, Within
from sift.kernel.db import Connection, in_clause
from sift.kernel.hardware import HardwareReport
from sift.kernel.ids import new_id
from sift.kernel.ledger import NAME_NOW
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.media_refusals import refused_for_good, verdict_code
from sift.kernel.memo import PacedAnswer
from sift.kernel.ml import pictures
from sift.kernel.ml.weights import Progress
from sift.kernel.vocabulary import VIA_WATERMARK, Subject
from sift.kernel.wiring import Part
from sift.kernel.workbench import Recorder
from sift.slices.watermarks import frames, signatures, weights
from sift.slices.watermarks import settings as watermark_settings
from sift.slices.watermarks.reader import Reader
from sift.slices.watermarks.store import Read, Store

log = get_logger(__name__)

PRODUCT = "watermarks"

FROM_WATERMARK = "watermark"

QUEUE = "watermarks"

_HOSTS: dict[str, str] = {
    **dict(signatures.SIGNATURES),
    **{studio: host for host, studio in signatures.STUDIOS.items()},
}


async def _every_folder_wants_it() -> Within | None:
    return None


class SettingsReader(Protocol):
    async def get_app(self, key: str) -> Any: ...


def _locked(viewer: Viewer | None) -> str | None:
    return None if viewer is None or viewer.show_hidden else viewer.id


class WatermarkService:
    def __init__(
        self,
        *,
        store: Store,
        content: ContentStore,
        repository: Repository,
        settings: Settings,
        hardware: HardwareReport,
        preferences: SettingsReader,
        recorder: Recorder | None = None,
        reader: Reader | None = None,
    ) -> None:
        self._store = store
        self._content = content
        self._unread = PacedAnswer(lambda: self._content.coming_count(PRODUCT))
        self._repository = repository
        self._settings = settings
        self._hardware = hardware
        self._preferences = preferences
        self._recorder = recorder
        self._reader = reader
        self._device = ""
        self._within: Callable[[], Awaitable[Within | None]] = _every_folder_wants_it

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def store(self) -> Store:
        return self._store

    async def enabled(self) -> bool:
        return bool(await self._preferences.get_app(watermark_settings.ENABLED_KEY))

    async def device(self) -> str:
        return str(await self._preferences.get_app(watermark_settings.DEVICE_KEY))

    async def models(self) -> Reader:
        device = await self.device()
        if self._reader is not None and self._device and self._device != device:
            self._reader.unload()
            self._reader = None
        if self._reader is None:
            self._reader = Reader(self._settings, self._hardware, device=device)
        self._device = device
        return self._reader

    def release(self) -> None:
        if self._reader is not None:
            self._reader.unload()
            self._reader = None

    async def ready(self) -> tuple[bool, str | None]:
        if not await self.enabled():
            return False, None
        models = await self.models()
        if not models.installed():
            return False, ("You need to download the watermark models first.")
        broken = models.broken
        if broken is not None:
            return False, broken
        return True, None

    async def install_models(
        self, *, progress: Progress | None = None, force: bool = False
    ) -> list[str]:
        store = weights.store(self._settings)
        installed = []
        for weight in weights.working_set():
            if store.installed(weight) and not force:
                continue
            await store.fetch(weight, progress=progress, fresh=force)
            installed.append(weight.id)
        return installed

    async def read_files(self, viewer: Viewer | None = None) -> int:
        return await self._store.read_count(weights.REVISION, less_hidden_of=_locked(viewer))

    async def marks_found(self, viewer: Viewer | None = None) -> int:
        return await self._store.found_count(less_hidden_of=_locked(viewer))

    def follow_folders(self, within: Callable[[], Awaitable[Within | None]]) -> None:
        self._within = within

    async def waiting(self) -> int | None:
        lack = replace(
            self._store.lack(weights.REVISION), product=PRODUCT, within=await self._within()
        )
        counted = await self._content.count_lacking_kept([lack])
        return None if counted is None else counted.each[0]

    async def unread(self) -> int:
        return await self._unread.get()

    def never_read(self) -> Lack:
        return self._store.never_read()

    async def lack(self) -> Lack | None:
        allowed, _ = await self.ready()
        if not allowed:
            return None
        return self._store.lack(weights.REVISION)

    async def unread_among(self, asset_ids: Sequence[str]) -> set[str]:
        allowed, _ = await self.ready()
        if not allowed:
            return set()
        return await self._store.unread_among(weights.REVISION, asset_ids)

    async def forget_reads(self) -> int:
        return await self._store.forget_everything()

    async def visible_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> set[str]:
        allowed = set()
        for asset_id in asset_ids:
            if await self._repository.can_view(viewer, asset_id):
                allowed.add(asset_id)
        return allowed

    async def read_asset(self, asset_id: str) -> Read | None:
        allowed, _ = await self.ready()
        if not allowed:
            return None
        try:
            source = await media.resolve_decodable(self._content, asset_id, settings=self._settings)
        except media.NoReadableCopy:
            log.info("watermarks.no_copy", asset_id=asset_id)
            return None
        asset = source.asset
        if not asset.width or not asset.height:
            if asset.probed_at is not None:
                await self._content.record_verdict(
                    asset_id,
                    PRODUCT,
                    code="no_picture",
                    reason="This file doesn't contain a picture Sift can check for a watermark.",
                )
                log.info("watermarks.gave_up", asset_id=asset_id, code="no_picture")
            return None

        try:
            stacked = await frames.read(
                source.path,
                media_type=str(asset.media_type),
                width=int(asset.width),
                height=int(asset.height),
                duration_ms=int(asset.duration_ms or 0),
                settings=self._settings,
            )
        except media.FFmpegError as error:
            if not refused_for_good(str(error)):
                raise
            code = "no_frame" if asset.media_type != "video" else "no_frame_decoded"
            code = verdict_code(str(error), code)
            await self._content.record_verdict(
                asset_id, PRODUCT, code=code, reason=pictures.damaged(str(error))
            )
            log.info("watermarks.gave_up", asset_id=asset_id, code=code, detail=str(error))
            return None
        models = await self.models()
        lines = await models.read_frame(stacked)
        read_text = [line.text for line in lines]
        mark = signatures.best_mark(read_text)
        found = None
        if mark is not None:
            found = Read(
                text=mark.text,
                kind=mark.kind,
                site=mark.site or "",
                username=mark.username,
                confidence=_confidence_of(lines),
                frame_ms=_moment_of(asset),
            )
        await self._settle(
            asset_id, str(asset.identity), mark, found, signatures.tags_in(read_text)
        )
        log.info(
            "watermarks.read",
            asset_id=asset_id,
            kind=None if mark is None else mark.kind,
            site=None if found is None else found.site,
            exact=mark.exact if mark is not None else False,
        )
        return found

    async def _settle(
        self,
        asset_id: str,
        identity: str,
        mark: signatures.Mark | None,
        found: Read | None,
        tags: Sequence[str],
    ) -> None:
        async with self._store.write() as connection:
            await self._store.remember_on(
                connection,
                asset_id=asset_id,
                revision=weights.REVISION,
                identity=identity,
                found=1 if found is not None else 0,
            )
            for tag in tags:
                await self._store.tag_on(
                    connection, asset_id=asset_id, tag=tag, tag_id=new_id(), source=FROM_WATERMARK
                )
            if found is None or mark is None:
                await self._store.clear_read_on(connection, asset_id)
                return
            await self._store.record_on(connection, asset_id=asset_id, read=found)
            named_site = ""
            if mark.site is not None and mark.exact:
                named_site = await self._file(
                    connection,
                    asset_id=asset_id,
                    site=mark.site,
                    username=mark.username,
                    alias=mark.host if mark.kind == signatures.STUDIO else None,
                )
            elif mark.site is not None:
                named_site, _ = await self._site_now(connection, mark.site)
            elif mark.kind == signatures.USERNAME:
                await self._attribute_bare_username(
                    connection, asset_id=asset_id, username=mark.username or ""
                )
            await self._store.name_site_on(connection, asset_id, named_site)

    async def _site_now(self, connection: Connection, site: str) -> tuple[str, str | None]:
        host = _HOSTS.get(site)
        key = host_key(host) if host is not None else None
        if key is not None:
            filed = await site_for_key_on(connection, key)
            if filed is not None:
                return filed[1], key
        return site, key

    async def _file(
        self,
        connection: Connection,
        *,
        asset_id: str,
        site: str,
        username: str | None,
        alias: str | None = None,
    ) -> str:
        site, key = await self._site_now(connection, site)
        known = await self._store.usernames_on(connection, site)
        named = signatures.nearest_username(username, known) if username is not None else None
        if named is None:
            site_id = await catalog.file_assets_under_site_on(
                connection,
                asset_ids=[asset_id],
                site=site,
                source=FROM_WATERMARK,
                made=catalog.by_sift(VIA_WATERMARK),
            )
            if key is not None:
                await keep_site_key_on(connection, key, site_id)
            if alias is not None:
                await catalog.add_site_alias_on(connection, site_id=site_id, alias=alias)
            where = site
            username_id = None
        else:
            site_id, username_id = await catalog.seed_site_username_on(
                connection,
                site=site,
                name=named,
                made=catalog.by_sift(VIA_WATERMARK),
            )
            if key is not None:
                await keep_site_key_on(connection, key, site_id)
            wrote = await catalog.link_username_to_asset_on(
                connection, asset_id=asset_id, username_id=username_id, source=FROM_WATERMARK
            )
            if not wrote:
                return site
            where = f"{named} on {site}"
        await self._receipt(
            connection,
            asset_id=asset_id,
            where=where,
            username_id=username_id,
            site=site,
        )
        return site

    async def _attribute_bare_username(
        self, connection: Connection, *, asset_id: str, username: str
    ) -> None:
        where = await self._store.sites_with_username(connection, username)
        if len(where) != 1:
            return
        site, username_id, named = where[0]
        wrote = await catalog.link_username_to_asset_on(
            connection, asset_id=asset_id, username_id=username_id, source=FROM_WATERMARK
        )
        if not wrote:
            return
        await self._receipt(
            connection,
            asset_id=asset_id,
            where=f"{named} on {site}",
            username_id=username_id,
            site=site,
        )

    async def _receipt(
        self,
        connection: Connection,
        *,
        asset_id: str,
        where: str,
        username_id: str | None,
        site: str,
    ) -> None:
        if self._recorder is None:
            return
        under = (
            username_id
            if username_id is not None
            else await self._store.unattributed_on(connection, site)
        )
        asked, values = in_clause(NAME_NOW["asset"], [asset_id])
        rows = await connection.execute_fetchall(asked, values)
        name = next((str(row["name"]) for row in rows if row["name"]), None)
        await self._recorder.record_on(
            connection,
            queue=QUEUE,
            user_id=None,
            via=VIA_WATERMARK,
            title=(
                f"Added {name} to {where} from a watermark"
                if name
                else f"Added to {where} from a watermark"
            ),
            detail=(
                f"Sift read {where} from a watermark on {name or 'the picture'}, and added the "
                "file there."
            ),
            payload=json.dumps(
                {
                    "kind": "filed",
                    "username_id": username_id,
                    "site": site,
                    "assets": [asset_id],
                }
            ),
            subjects=[Subject(kind="asset", id=asset_id)],
            verb="filed",
            object=(
                None
                if under is None
                else LedgerObject(
                    kind="username", id=under, name=site if username_id is None else None
                )
            ),
        )

    async def take_back(
        self, *, username_id: str | None, site: str | None, asset_ids: Sequence[str]
    ) -> bool:
        if not asset_ids:
            return False
        async with self._store.write() as connection:
            where = username_id
            if where is None and site is not None:
                where = await self._store.unattributed_on(connection, site)
            if where is None:
                return False
            removed = await self._store.unfile_on(
                connection, username_id=where, source=FROM_WATERMARK, asset_ids=asset_ids
            )
            if removed:
                await self._store.refuse_on(connection, asset_ids)
                for asset_id in asset_ids:
                    await self._store.clear_read_on(connection, asset_id)
                told = EVERY_ADMIN
                on = await self._store.site_of_on(connection, where)
                if on is not None:
                    told |= await bump_stamps_for_object(connection, ObjectType.SITE, on)
                announce(told, About.LIBRARY)
        return removed > 0


def _confidence_of(lines: Sequence[Any]) -> float:
    return max(
        (line.confidence for line in lines if signatures.mark_in(line.text) is not None),
        default=0.0,
    )


def _moment_of(asset: Any) -> int:
    if str(asset.media_type) != "video":
        return 0
    return int((asset.duration_ms or 0) * frames.FRACTION)


SERVICE: Part[WatermarkService] = Part("watermarks")
