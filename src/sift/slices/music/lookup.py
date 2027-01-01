# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: AcoustID matches a song only within 7 seconds of the length it is sent

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sift.kernel.access.catalog import kept_local_over
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce, who_may_see_these_files
from sift.kernel.content import songs
from sift.kernel.content.identity import MUSIC_FROM_ACOUSTID, cleaned_song, seed_music_on
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    JobContext,
    JobFailedPermanently,
    WaitingForPassword,
    register_handler,
)
from sift.kernel.jobs.quiet_hours import WHEN_QUIET, WHEN_WORK
from sift.kernel.jobs.schedules import when_key
from sift.kernel.log import get_logger
from sift.kernel.refused import Answered
from sift.kernel.seams import SettingsSeam
from sift.kernel.secret_store import SecretStore
from sift.kernel.wiring import Part
from sift.slices.music.acoustid import (
    FIRST_VALUES,
    AcoustIDClient,
    AcoustIDRefused,
    AcoustIDUnreachable,
    Chosen,
    choose,
    compress,
)
from sift.slices.music.settings import LOOKUP_KEY, LOOKUP_ROUTE_KEY
from sift.slices.music.store import LookupKept, NameStore, OwedPage

log = get_logger(__name__)

MUSIC_LOOKUP = "music_lookup"

MUSIC_LOOKUP_CATCH_UP = "music_lookup_catch_up"

LOOKUP_TASK = "music-lookup"

NOT_READY = "Turn on Name Songs with AcoustID and save your AcoustID key first."

CATCH_UP_PAGE = 500

LENGTH_STEPS: tuple[int, ...] = (0, -13, 13)

ASK_AGAIN_AFTER_DAYS = 30
_DAY_S = 86_400

NOTHING_TO_ASK_AGAIN = "There aren't any files to look up again."

SHORTEST_MS = 30_000

_ANY_AGE = 2**62


class FingerprintOf(Protocol):
    async def __call__(self, asset_id: str) -> Any: ...


Enqueue = Callable[..., Awaitable[str]]

Spread = Callable[[str], Awaitable[Sequence[str]]]


class LookupNotReady(Answered):
    status = 409


@dataclass(frozen=True, slots=True)
class LookupPlan:
    files: int
    first: tuple[str, ...] = ()
    not_known: int = 0


def lengths_for(duration_ms: int) -> tuple[int, ...]:
    own = round(duration_ms / 1000)
    out: list[int] = []
    for step in LENGTH_STEPS:
        length = own + step
        if length > 0 and length not in out:
            out.append(length)
    return tuple(out)


class LookupStarter:
    def __init__(
        self,
        names: NameStore,
        settings: SettingsSeam,
        *,
        enqueue: Enqueue,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._names = names
        self._settings = settings
        self._enqueue = enqueue
        self._clock = clock

    def asked_before(self) -> int:
        return int(self._clock()) - ASK_AGAIN_AFTER_DAYS * _DAY_S

    async def consider(self, asset_id: str) -> bool:
        if not await self.starts_on_its_own():
            return False
        if not await self._ready() or not await self._worth_asking(asset_id):
            return False
        await self._enqueue(
            MUSIC_LOOKUP, {"asset_id": asset_id}, priority=BACKGROUND_PRIORITY, dedupe=True
        )
        return True

    async def starts_on_its_own(self) -> bool:
        return await self._settings.get_app(when_key(LOOKUP_TASK)) in (WHEN_WORK, WHEN_QUIET)

    async def owed(self) -> int:
        return (await self.plan(first=0)).files

    async def not_known(self) -> int:
        return (await self.plan_again()).not_known

    async def plan_again(self) -> LookupPlan:
        ready = await self._ready()
        files = unknown = 0
        after = ""
        before = self.asked_before()
        while True:
            page = await self._names.not_known_page(
                after=after, limit=CATCH_UP_PAGE, shortest_ms=SHORTEST_MS, before=_ANY_AGE
            )
            kept = await self._kept_local_among(page.files)
            asked = [one for one in page.files if one not in kept]
            unknown += len(asked)
            if ready and asked:
                files += len(
                    await self._names.wanting_asking_again(
                        asked, shortest_ms=SHORTEST_MS, before=before
                    )
                )
            if page.last is None:
                return LookupPlan(files=files, not_known=unknown)
            after = page.last

    async def start_again(self, *, requested_by: str) -> tuple[str | None, int]:
        refused = await self.cannot_run()
        if refused is not None:
            raise LookupNotReady(refused)
        files = (await self.plan_again()).files
        if files == 0:
            return None, 0
        job_id = await self._enqueue(
            MUSIC_LOOKUP_CATCH_UP,
            {"again": True},
            requested_by=requested_by,
            dedupe=True,
        )
        return job_id, files

    async def cannot_run(self) -> str | None:
        return None if await self._ready() else NOT_READY

    async def start_catch_up(self, *, at: str, requested_by: str) -> str | None:
        refused = await self.cannot_run()
        if refused is not None:
            raise LookupNotReady(refused)
        if (await self.plan(first=0)).files == 0:
            return None
        return await self._enqueue(
            MUSIC_LOOKUP_CATCH_UP,
            {},
            requested_by=requested_by,
            at=at,
            dedupe=True,
        )

    async def start_for_files(
        self, asset_ids: Sequence[str], *, requested_by: str, again: bool = False
    ) -> tuple[str | None, list[str]]:
        refused = await self.cannot_run()
        if refused is not None:
            raise LookupNotReady(refused)
        wanted = [
            one
            for one in dict.fromkeys(asset_ids)
            if (
                await self._worth_asking_again(one, before=0)
                if again
                else await self._worth_asking(one)
            )
        ]
        if not wanted:
            return None, []
        job_id = await self._enqueue(
            MUSIC_LOOKUP_CATCH_UP,
            {"files": wanted, "again": True} if again else {"files": wanted},
            requested_by=requested_by,
            dedupe=True,
        )
        return job_id, wanted

    async def catch_up(self, context: JobContext) -> None:
        after = ""
        queued = 0
        chosen = context.job.payload.get("files")
        again = bool(context.job.payload.get("again"))
        before = 0 if isinstance(chosen, list) else self.asked_before()
        while True:
            if isinstance(chosen, list):
                page = OwedPage(files=tuple(str(one) for one in chosen), last=None)
            elif again:
                page = await self._names.not_known_page(
                    after=after, limit=CATCH_UP_PAGE, shortest_ms=SHORTEST_MS, before=before
                )
            else:
                page = await self._names.owed_lookups(
                    after=after, limit=CATCH_UP_PAGE, shortest_ms=SHORTEST_MS
                )
            for asset_id in page.files:
                worth = (
                    await self._worth_asking_again(asset_id, before=before)
                    if again
                    else await self._worth_asking(asset_id)
                )
                if await self._ready() and worth:
                    await context.enqueue_child(
                        MUSIC_LOOKUP,
                        {"asset_id": asset_id, "again": True} if again else {"asset_id": asset_id},
                        priority=context.hands_out_at,
                        dedupe=True,
                    )
                    queued += 1
            if page.last is None:
                break
            after = page.last
        log.info("music.lookup_catch_up", queued=queued)
        await context.set_note(_queued(queued))
        await context.set_progress(1.0)

    async def plan(self, *, first: int) -> LookupPlan:
        if not await self._ready():
            return LookupPlan(files=0)
        files = 0
        named: list[str] = []
        after = ""
        while True:
            page = await self._names.owed_lookups(
                after=after, limit=CATCH_UP_PAGE, shortest_ms=SHORTEST_MS
            )
            worth = await self._worth_asking_among(page.files)
            for asset_id in page.files:
                if asset_id in worth:
                    files += 1
                    if len(named) < first:
                        named.append(asset_id)
            if page.last is None:
                return LookupPlan(files=files, first=tuple(named))
            after = page.last

    async def _worth_asking(self, asset_id: str) -> bool:
        if not await self._names.wants_lookup(asset_id, shortest_ms=SHORTEST_MS):
            return False
        return not await kept_local_over(self._names.database, asset_id)

    async def _worth_asking_among(self, asset_ids: Sequence[str]) -> set[str]:
        wanted = await self._names.wanting_lookup(asset_ids, shortest_ms=SHORTEST_MS)
        return wanted - await self._kept_local_among(list(wanted))

    async def _kept_local_among(self, asset_ids: Sequence[str]) -> set[str]:
        return {one for one in asset_ids if await kept_local_over(self._names.database, one)}

    async def _worth_asking_again(self, asset_id: str, *, before: int) -> bool:
        if not await self._names.wants_asking_again(
            asset_id, shortest_ms=SHORTEST_MS, before=before
        ):
            return False
        return not await kept_local_over(self._names.database, asset_id)

    async def _ready(self) -> bool:
        return (
            bool(await self._settings.get_app(LOOKUP_KEY))
            and await self._names.key_id() is not None
        )


def _queued(count: int) -> str:
    if count == 0:
        return "There weren't any files to look up on AcoustID."
    files = "1 file" if count == 1 else f"{count:,} files"
    return f"Queued {files} to be looked up on AcoustID."


class LookupTask:
    def __init__(
        self,
        names: NameStore,
        settings: SettingsSeam,
        secrets: SecretStore,
        client: AcoustIDClient,
        *,
        fingerprint_of: FingerprintOf,
        spread: Spread,
        touched: Callable[[Sequence[str]], Awaitable[None]],
    ) -> None:
        self._names = names
        self._settings = settings
        self._secrets = secrets
        self._client = client
        self._fingerprint_of = fingerprint_of
        self._spread = spread
        self._touched = touched

    async def run(self, context: JobContext) -> None:
        asset_id = str(context.payload.get("asset_id") or "")
        if not asset_id:
            raise ValueError("a music lookup needs the id of its file")
        opened = await self._opened_key(context, asset_id)
        if opened is None:
            return
        again = bool(context.payload.get("again"))
        wanted = (
            await self._names.wants_asking_again(asset_id, shortest_ms=SHORTEST_MS, before=0)
            if again
            else await self._names.wants_lookup(asset_id, shortest_ms=SHORTEST_MS)
        )
        if not wanted:
            return
        if await kept_local_over(self._names.database, asset_id):
            log.info("music.lookup_off", asset_id=asset_id, reason="kept local")
            return

        kept = await self._fingerprint_of(asset_id)
        asset = await context.content.get(asset_id)
        if kept is None or asset is None or not kept.values:
            return
        duration_ms = asset.duration_ms or kept.duration_ms
        fingerprint = compress(kept.values[:FIRST_VALUES], kept.algorithm)
        route = await self._settings.get_app(LOOKUP_ROUTE_KEY)

        sent: list[int] = []
        chosen: Chosen | None = None
        try:
            for length in lengths_for(int(duration_ms)):
                sent.append(length)
                answer = await self._client.ask(
                    opened.decode("utf-8"), fingerprint, length, route=route
                )
                chosen = choose(answer.results)
                if chosen is not None:
                    break
        except AcoustIDUnreachable as failure:
            status = "refused" if isinstance(failure, AcoustIDRefused) else "failed"
            await self._names.keep_lookup(
                asset_id, LookupKept(status=status, lengths_sent=tuple(sent))
            )
            log.warning("music.lookup_" + status, asset_id=asset_id, sent=len(sent))
            raise JobFailedPermanently(str(failure)) from failure
        await context.set_progress(1.0)
        await self._keep(asset_id, tuple(sent), chosen)

    async def _opened_key(self, context: JobContext, asset_id: str) -> bytes | None:
        if not bool(await self._settings.get_app(LOOKUP_KEY)):
            log.info("music.lookup_off", asset_id=asset_id, reason="switched off")
            return None
        secret_id = await self._names.key_id()
        if secret_id is None:
            log.info("music.lookup_off", asset_id=asset_id, reason="no key")
            return None
        master = await context.master_key()
        if master is None:
            raise WaitingForPassword("the AcoustID key")
        opened = await self._secrets.open(secret_id, master)
        if opened is None:
            log.info("music.lookup_off", asset_id=asset_id, reason="key unreadable")
            return None
        return opened

    async def _keep(self, asset_id: str, sent: tuple[int, ...], chosen: Chosen | None) -> None:
        if chosen is None:
            await self._names.keep_lookup(asset_id, LookupKept(status="nothing", lengths_sent=sent))
            log.info("music.lookup_nothing", asset_id=asset_id, sent=len(sent))
            return
        song = cleaned_song(chosen.song)
        async with self._names.database.write() as connection:
            await NameStore.keep_lookup_on(
                connection,
                asset_id,
                LookupKept(
                    status="named",
                    lengths_sent=sent,
                    recording_id=chosen.recording_id,
                    title=chosen.title,
                    artists=chosen.artists,
                    score=chosen.score,
                ),
            )
            written = False
            if song and not await NameStore.refused_on(connection, asset_id, song):
                written = await seed_music_on(
                    connection,
                    asset_id,
                    song,
                    source=MUSIC_FROM_ACOUSTID,
                    facts={"score": round(chosen.score, 3), "recording": chosen.recording_id},
                    recording_id=chosen.recording_id,
                    score=chosen.score,
                )
            credited = False
            song_id = await songs.song_of_recording(connection, chosen.recording_id)
            if song_id is not None:
                credited = await songs.credit_where_none(
                    connection,
                    song_id,
                    list(chosen.artist_names) or songs.split_artists(chosen.artists),
                    source=songs.CREDIT_FROM_ACOUSTID,
                )
            if written or credited:
                announce(await who_may_see_these_files(connection, [asset_id]), About.LIBRARY)
            announce(EVERY_ADMIN, About.JOBS)
        log.info("music.lookup_named", asset_id=asset_id, written=written, sent=len(sent))
        if written:
            await self._touched([asset_id])
            await self._spread(asset_id)


def register_handlers(task: LookupTask, starter: LookupStarter) -> None:
    register_handler(
        MUSIC_LOOKUP,
        task.run,
        name="Looking up a Song on AcoustID",
        counts="files looked up on AcoustID",
    )
    register_handler(
        MUSIC_LOOKUP_CATCH_UP,
        starter.catch_up,
        name="Choosing files to look up on AcoustID",
        alone=True,
    )


class LookupSettings:
    def __init__(
        self, names: NameStore, secrets: SecretStore, client: AcoustIDClient, settings: SettingsSeam
    ) -> None:
        self._names = names
        self._secrets = secrets
        self._client = client
        self._settings = settings

    async def state(self, master_key: bytes | None) -> dict[str, object]:
        secret_id = await self._names.key_id()
        ready = (
            secret_id is not None
            and master_key is not None
            and await self._secrets.open(secret_id, master_key) is not None
        )
        return {
            "on": bool(await self._settings.get_app(LOOKUP_KEY)),
            "key_set": secret_id is not None,
            "key_ready": ready,
            "route": await self._settings.get_app(LOOKUP_ROUTE_KEY),
        }

    async def set_key(self, key: str, master_key: bytes) -> None:
        cleaned = key.strip()
        if not cleaned:
            raise ValueError("an AcoustID key cannot be empty")
        before = await self._names.key_id()
        secret_id = await self._secrets.seal(cleaned.encode("utf-8"), master_key)
        await self._names.set_key_id(secret_id)
        if before is not None and before != secret_id:
            await self._secrets.forget(before)
        log.info("music.lookup_key_set")

    async def forget_key(self) -> bool:
        before = await self._names.key_id()
        if before is None:
            return False
        await self._names.drop_key_id()
        await self._secrets.forget(before)
        log.info("music.lookup_key_removed")
        return True

    async def check(self, master_key: bytes | None) -> tuple[bool, str]:
        secret_id = await self._names.key_id()
        if secret_id is None:
            return False, "You haven't added an AcoustID key."
        if master_key is None:
            return False, (
                "Your AcoustID key is locked because Sift restarted. In Settings > Stash-boxes,"
                " click Unlock and enter your password."
            )
        opened = await self._secrets.open(secret_id, master_key)
        if opened is None:
            return False, "Sift can't open your AcoustID key. Delete it and enter it again."
        route = await self._settings.get_app(LOOKUP_ROUTE_KEY)
        return await self._client.check(opened.decode("utf-8"), route=route)


LOOKUP: Part[LookupSettings] = Part("music_lookup_settings")

LOOKUP_STARTER: Part[LookupStarter] = Part("music_lookup_starter")
