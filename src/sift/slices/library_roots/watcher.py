# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import stat as stat_module
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path, PurePosixPath

from watchdog.events import (
    EVENT_TYPE_CLOSED,
    EVENT_TYPE_CREATED,
    EVENT_TYPE_DELETED,
    EVENT_TYPE_MODIFIED,
    EVENT_TYPE_MOVED,
    FileSystemEvent,
    FileSystemEventHandler,
)
from watchdog.observers import Observer
from watchdog.observers.api import BaseObserver
from watchdog.observers.polling import PollingEmitter, PollingObserver

from sift.kernel import lanes
from sift.kernel.content import LibraryStore, Root, RootKind, check_rel_path
from sift.kernel.jobs import JobQueue, JobSwitchedOff
from sift.kernel.jobs.tuning import CATCH_UP_PRIORITY, JUST_CHANGED_PRIORITY
from sift.kernel.log import get_logger
from sift.kernel.long_paths import plain_path, stat_whole, system_tree
from sift.kernel.paths import is_absence
from sift.kernel.threads import waits_on_storage
from sift.kernel.wiring import Part
from sift.slices.library_roots.jobs import (
    MOST_NAMED_PATHS,
    RECONCILE,
    SCAN,
    WORTH_OPENING,
    naming,
    scan_shape,
)

if sys.platform == "win32":  # pragma: no cover
    from sift.slices.library_roots.native_watch import SafeWindowsApiObserver

log = get_logger(__name__)

QUIET_SECONDS = 3.0

TICK_SECONDS = 0.5

DEFAULT_POLL_SECONDS = 5.0

_STOP_SECONDS = 5.0


POLL_WALK_SHARE = 0.25

MAX_POLL_REST_SECONDS = 300.0

_NATIVE_WATCH_IS_SAFE = True

REATTACH_FIRST_SECONDS = 5.0
REATTACH_MOST_SECONDS = MAX_POLL_REST_SECONDS

_SETTLE_RECHECK_SECONDS = 0.5

_STOP_CHECK_SECONDS = 1.0

_WINDOWS = sys.platform == "win32"


class _PacedPollingEmitter(PollingEmitter):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._rest_seconds = 0.0
        self._reported = False

    def queue_events(self, timeout: float) -> None:
        waited = min(MAX_POLL_REST_SECONDS, max(timeout, self._rest_seconds))
        began = time.monotonic()
        super().queue_events(waited)
        walked = max(0.0, (time.monotonic() - began) - waited)
        self._rest_seconds = walked * (1.0 / POLL_WALK_SHARE - 1.0)
        if not self._reported and self._rest_seconds > timeout:
            self._reported = True
            log.info(
                "library.watch_paced",
                path=str(self.watch.path),
                walk_seconds=round(walked, 1),
                resting_seconds=round(min(MAX_POLL_REST_SECONDS, self._rest_seconds), 1),
            )


class _PacedPollingObserver(PollingObserver):
    def __init__(self, *, timeout: float) -> None:
        BaseObserver.__init__(self, _PacedPollingEmitter, timeout=timeout)


@dataclass(slots=True)
class _Pending:
    due: float
    paths: set[str] | None = None
    sizes: dict[str, tuple[int, int]] = field(default_factory=dict)

    def note(self, rel_path: str | None) -> None:
        if self.paths is None:
            return
        if rel_path is None:
            self.paths = None
            return
        self.paths.add(rel_path)
        if len(self.paths) > MOST_NAMED_PATHS:
            self.paths = None


SCAN_COOLDOWN_SECONDS = 60.0

WATCHED_EVENTS = frozenset(
    {
        EVENT_TYPE_CREATED,
        EVENT_TYPE_MODIFIED,
        EVENT_TYPE_MOVED,
        EVENT_TYPE_DELETED,
        EVENT_TYPE_CLOSED,
    }
)


NAMEABLE = frozenset(
    {EVENT_TYPE_CREATED, EVENT_TYPE_MODIFIED, EVENT_TYPE_CLOSED, EVENT_TYPE_DELETED}
)


def _can_be_named(event: FileSystemEvent) -> bool:
    if event.event_type in NAMEABLE:
        return True
    if event.event_type != EVENT_TYPE_MOVED:
        return False
    destination = getattr(event, "dest_path", None)
    if not destination:
        return False
    if not event.src_path:
        # quirk: A rename on an SMB share can arrive unpaired, with an empty source
        return True
    return Path(str(event.src_path)).parent == Path(str(destination)).parent


def _may_be_a_folder(event: FileSystemEvent) -> bool:
    # quirk: Windows reports a folder moved away as one event for its name, and not that it was a folder
    return event.is_directory or Path(str(event.src_path)).suffix.lower() not in WORTH_OPENING


def _told(raw: object) -> Path:
    return Path(plain_path(str(raw)))


class _Events(FileSystemEventHandler):
    def __init__(
        self,
        root_id: str,
        loop: asyncio.AbstractEventLoop,
        notify: Callable[[str, Path, bool], None],
        went: Callable[[str, Path], None] = lambda _root_id, _path: None,
    ) -> None:
        self._root_id = root_id
        self._loop = loop
        self._notify = notify
        self._went = went
        self._live = True

    def detach(self) -> None:
        self._live = False

    @property
    def live(self) -> bool:
        return self._live

    def on_any_event(self, event: FileSystemEvent) -> None:
        if not self._live:
            return
        if event.event_type not in WATCHED_EVENTS:
            return
        if event.event_type == EVENT_TYPE_DELETED and _may_be_a_folder(event):
            self._loop.call_soon_threadsafe(self._went, self._root_id, _told(event.src_path))
            return
        if event.is_directory:
            return
        for raw in (event.src_path, getattr(event, "dest_path", None)):
            if not raw:
                continue
            path = _told(raw)
            if path.suffix.lower() not in WORTH_OPENING:
                continue
            self._loop.call_soon_threadsafe(self._notify, self._root_id, path, _can_be_named(event))


@dataclass(frozen=True, slots=True)
class _Look:
    sizes: dict[str, tuple[int, int]]
    folder_is_there: bool


def _measure(base: Path, rel_dir: str, rel_paths: list[str]) -> _Look:
    seen: dict[str, tuple[int, int]] = {}
    for rel_path in rel_paths:
        try:
            stat = stat_whole(base / rel_path)
        except OSError:
            continue
        seen[rel_path] = (stat.st_size, stat.st_mtime_ns)
    here = base / rel_dir if rel_dir else base
    try:
        folder_is_there = stat_module.S_ISDIR(stat_whole(here).st_mode)
    except NotADirectoryError:
        folder_is_there = False
    except OSError as error:
        # quirk: A network share that dropped raises the same error class as a folder that is gone
        folder_is_there = not is_absence(error, under=base)
    return _Look(sizes=seen, folder_is_there=folder_is_there)


class LibraryWatcher:
    def __init__(
        self,
        library: LibraryStore,
        queue: JobQueue,
        *,
        quiet_seconds: float = QUIET_SECONDS,
        tick_seconds: float = TICK_SECONDS,
        cooldown_seconds: float = SCAN_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        reattach_seconds: float = REATTACH_FIRST_SECONDS,
    ) -> None:
        self._library = library
        self._queue = queue
        self._quiet = quiet_seconds
        self._tick = tick_seconds
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._observers: list[BaseObserver] = []
        self._handlers: list[_Events] = []
        self._bases: dict[str, Path] = {}
        self._pending: dict[tuple[str, str], _Pending] = {}
        self._last_scan: dict[tuple[str, str], float] = {}
        self._went: dict[tuple[str, str], float] = {}
        self._task: asyncio.Task[None] | None = None
        self._attaching: asyncio.Task[None] | None = None
        self._watches: dict[str, tuple[BaseObserver, _Events]] = {}
        self._reattaching: dict[str, asyncio.Task[None]] = {}
        self._reattach_seconds = reattach_seconds
        self._known: set[str] | None = None
        self._matching = asyncio.Lock()
        self._switching = asyncio.Lock()

    async def follow(self, *, wanted: bool) -> None:
        async with self._switching:
            if wanted and self._task is None:
                await self.start()
            elif not wanted and self._task is not None:
                await self.stop()

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())
        self._attaching = asyncio.create_task(self.refresh())

    async def watching(self) -> None:
        if self._attaching is not None:
            await self._attaching

    async def refresh_if_watching(self) -> None:
        if self._task is not None:
            await self.refresh()

    async def refresh(self) -> None:
        async with self._matching:
            first = self._known is None
            roots = {root.id: root for root in await self._library.roots()}
            moved = {
                root_id
                for root_id, base in self._bases.items()
                if root_id in roots and Path(roots[root_id].abs_path) != base
            }
            for root_id in [one for one in self._watches if one not in roots or one in moved]:
                await self._drop(root_id)
            for root_id in [one for one in self._reattaching if one not in roots or one in moved]:
                task = self._reattaching.pop(root_id)
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            for root_id in [one for one in self._bases if one not in roots or one in moved]:
                del self._bases[root_id]
            loop = asyncio.get_running_loop()
            for root in roots.values():
                running = self._reattaching.get(root.id)
                if root.id in self._watches or (running is not None and not running.done()):
                    continue
                watching = await self._attached(root, loop)
                if watching is not None:
                    self._keep(root, watching)
                if first or (root.id in (self._known or set()) and root.id not in moved):
                    await self._catch_up(root.id)
            self._known = set(roots)

    async def _attached(
        self, root: Root, loop: asyncio.AbstractEventLoop
    ) -> tuple[BaseObserver, _Events] | None:
        attaching = asyncio.ensure_future(asyncio.to_thread(self._observe, root, loop))
        try:
            return await asyncio.shield(attaching)
        except asyncio.CancelledError:
            attaching.add_done_callback(_let_go_late)
            raise

    def _keep(self, root: Root, watching: tuple[BaseObserver, _Events]) -> None:
        observer, handler = watching
        self._observers.append(observer)
        self._handlers.append(handler)
        self._watches[root.id] = watching
        self._bases[root.id] = Path(root.abs_path)

    async def _drop(self, root_id: str) -> None:
        dead = self._watches.pop(root_id, None)
        if dead is not None:
            observer, handler = dead
            with contextlib.suppress(ValueError):
                self._observers.remove(observer)
            with contextlib.suppress(ValueError):
                self._handlers.remove(handler)
            await asyncio.to_thread(_let_go, [observer], [handler])

    def _ended(self, root_id: str, handler: _Events, loop: asyncio.AbstractEventLoop) -> None:
        loop.call_soon_threadsafe(self._watch_ended, root_id, handler)

    def _watch_ended(self, root_id: str, handler: _Events) -> None:
        current = self._watches.get(root_id)
        if not handler.live or current is None or current[1] is not handler:
            return
        running = self._reattaching.get(root_id)
        if running is not None and not running.done():
            return
        self._reattaching[root_id] = asyncio.create_task(self._reattach(root_id))

    async def _reattach(self, root_id: str) -> None:
        loop = asyncio.get_running_loop()
        await self._drop(root_id)
        delay = self._reattach_seconds
        attempts = 0
        while True:
            await asyncio.sleep(delay)
            attempts += 1
            root = await self._library.get_root(root_id)
            if root is None:
                self._bases.pop(root_id, None)
                return
            attaching = asyncio.ensure_future(asyncio.to_thread(self._observe, root, loop))
            try:
                watching = await asyncio.shield(attaching)
            except asyncio.CancelledError:
                late = await attaching
                if late is not None:
                    await asyncio.to_thread(_let_go, [late[0]], [late[1]])
                raise
            if watching is not None:
                self._keep(root, watching)
                log.info("library.watch_reattached", root_id=root_id, attempts=attempts)
                await self._catch_up(root_id)
                return
            delay = min(delay * 2, REATTACH_MOST_SECONDS)

    async def _cancel_reattaching(self) -> None:
        running = list(self._reattaching.values())
        self._reattaching.clear()
        for task in running:
            task.cancel()
        for task in running:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _catch_up(self, root_id: str) -> None:
        try:
            await self._queue.enqueue(
                RECONCILE, {"root_id": root_id}, dedupe=True, priority=CATCH_UP_PRIORITY
            )
        except JobSwitchedOff:
            return

    @waits_on_storage
    def _observe(
        self, root: Root, loop: asyncio.AbstractEventLoop
    ) -> tuple[BaseObserver, _Events] | None:
        watched = system_tree(root.abs_path)
        polling = root.kind is RootKind.NAS and not _NATIVE_WATCH_IS_SAFE
        handler = _Events(root.id, loop, self._notice, self._notice_gone)
        ended = partial(self._ended, root.id, handler, loop)
        observer = self._observer_for(root, loop, polling=polling, ended=ended)
        try:
            observer.schedule(handler, watched, recursive=True)
            observer.start()
        except OSError as exc:
            if not polling:
                log.info(
                    "library.watch_falling_back_to_polling", root_id=root.id, error=exc.strerror
                )
                polling = True
                observer = self._observer_for(root, loop, polling=True, ended=ended)
                try:
                    observer.schedule(handler, watched, recursive=True)
                    observer.start()
                except OSError as second:
                    log.warning("library.watch_failed", root_id=root.id, error=second.strerror)
                    return None
            else:
                log.warning("library.watch_failed", root_id=root.id, error=exc.strerror)
                return None
        log.info(
            "library.watching",
            root_id=root.id,
            kind=root.kind.value,
            polling=polling,
        )
        return observer, handler

    def _observer_for(
        self,
        root: Root,
        loop: asyncio.AbstractEventLoop,
        *,
        polling: bool,
        ended: Callable[[], None] | None = None,
    ) -> BaseObserver:
        if polling:
            return _PacedPollingObserver(timeout=DEFAULT_POLL_SECONDS)
        if _WINDOWS:
            return SafeWindowsApiObserver(
                timeout=_STOP_CHECK_SECONDS,
                on_overflow=partial(self._overflowed, root.id, loop),
                on_ended=ended,
            )
        return Observer()

    def _overflowed(self, root_id: str, loop: asyncio.AbstractEventLoop) -> None:
        loop.call_soon_threadsafe(lambda: asyncio.create_task(self._catch_up(root_id)))

    def _notice(self, root_id: str, path: Path, nameable: bool = True) -> None:
        try:
            rel_dir = self._folder_of(root_id, path)
            rel_path = self._path_of(root_id, path) if nameable else None
        except (LookupError, ValueError):
            return
        key = (root_id, rel_dir)
        pending = self._pending.get(key)
        if pending is None:
            pending = _Pending(due=0.0, paths=set())
            self._pending[key] = pending
        pending.due = self._clock() + self._quiet
        pending.note(rel_path)

    def _notice_gone(self, root_id: str, path: Path) -> None:
        try:
            key = (root_id, self._path_of(root_id, path))
        except (LookupError, ValueError):
            return
        self._went[key] = self._clock() + self._quiet

    async def _sweep_gone(self) -> None:
        now = self._clock()
        for key in [key for key, due in self._went.items() if due <= now]:
            del self._went[key]
            root_id, rel_dir = key
            if await self._library.folder_at(root_id, rel_dir) is None:
                continue
            try:
                look = await self._look_at(root_id, rel_dir, _Pending(due=now, paths=set()))
            except lanes.StoppedAnswering:
                self._went[key] = now + self._quiet
                continue
            if look is not None and not look.folder_is_there:
                self._folder_went(key, now)

    def _path_of(self, root_id: str, path: Path) -> str:
        base = self._bases.get(root_id)
        if base is None:
            raise LookupError(f"no watched root {root_id}")
        return check_rel_path(str(path.relative_to(base).as_posix()))

    def _folder_of(self, root_id: str, path: Path) -> str:
        base = self._bases.get(root_id)
        if base is None:
            raise LookupError(f"no watched root {root_id}")
        rel_dir = str(path.parent.relative_to(base).as_posix())
        return "" if rel_dir == "." else check_rel_path(rel_dir)

    async def _run(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._tick)
                await self._sweep_gone()
                await self._sweep_pending()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error("library.watch_loop_error", error=str(exc))

    async def _sweep_pending(self) -> None:
        now = self._clock()
        ready = [key for key, pending in self._pending.items() if pending.due <= now]
        for key in ready:
            pending = self._pending[key]
            last = self._last_scan.get(key)
            if pending.paths is None and last is not None and now - last < self._cooldown:
                pending.due = last + self._cooldown
                continue
            root_id, rel_dir = key
            try:
                look = await self._look_at(root_id, rel_dir, pending)
            except lanes.StoppedAnswering:
                pending.due = self._clock() + self._quiet
                continue
            if look is not None and not look.folder_is_there:
                self._folder_went(key, now)
                continue
            if look is not None and look.sizes != pending.sizes:
                pending.sizes = look.sizes
                pending.due = now + min(_SETTLE_RECHECK_SECONDS, self._quiet)
                continue
            del self._pending[key]
            self._last_scan[key] = now
            await self._scan(root_id, rel_dir, pending.paths)

    async def _look_at(self, root_id: str, rel_dir: str, pending: _Pending) -> _Look | None:
        base = self._bases.get(root_id)
        if base is None:
            return None
        return await lanes.ask(
            base / rel_dir / "any", partial(_measure, base, rel_dir, sorted(pending.paths or ()))
        )

    def _folder_went(self, key: tuple[str, str], now: float) -> None:
        root_id, rel_dir = key
        self._pending.pop(key, None)
        if rel_dir == "":
            log.info("library.watch_root_missing", root_id=root_id)
            return
        above = str(PurePosixPath(rel_dir).parent)
        parent = (root_id, "" if above == "." else above)
        waiting = self._pending.get(parent)
        if waiting is None:
            self._pending[parent] = _Pending(due=now)
        else:
            waiting.note(None)
        log.info("library.watch_folder_went", root_id=root_id)

    async def _scan(self, root_id: str, rel_dir: str, paths: set[str] | None = None) -> None:
        root = await self._library.get_root(root_id)
        if root is None or await self._library.folder_moving_at(root_id, rel_dir):
            return
        try:
            folder = (
                await self._library.root_folder(root_id)
                if rel_dir == ""
                else await self._library.upsert_folder(root_id, rel_dir)
            )
        except OSError:
            return
        if folder is None:
            return
        payload = scan_shape(root_id, folder)
        if paths:
            payload = naming(payload, sorted(paths))
        try:
            await self._queue.enqueue(SCAN, payload, dedupe=True, priority=JUST_CHANGED_PRIORITY)
        except JobSwitchedOff:
            return
        log.info(
            "library.watch_triggered_scan",
            root_id=root_id,
            folder_id=folder.id,
            named=len(paths) if paths else None,
        )

    @waits_on_storage
    def _stop_observers(self) -> None:
        watching = list(self._observers)
        handlers = list(self._handlers)
        self._observers.clear()
        self._handlers.clear()
        self._watches.clear()
        self._bases.clear()
        _let_go(watching, handlers)

    async def stop(self) -> None:
        if self._attaching is not None:
            self._attaching.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._attaching
            self._attaching = None
        await self._cancel_reattaching()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        async with self._matching:
            self._pending.clear()
            self._went.clear()
            self._known = None
            await asyncio.to_thread(self._stop_observers)


@waits_on_storage
def _let_go(watching: list[BaseObserver], handlers: list[_Events]) -> None:
    if not watching:
        return

    for handler in handlers:
        handler.detach()

    def _ask() -> None:
        for observer in watching:
            with contextlib.suppress(Exception):
                observer.stop()
        for observer in watching:
            observer.join(timeout=_STOP_SECONDS)

    asking = threading.Thread(target=_ask, name="library-watch-stop", daemon=True)
    asking.start()
    asking.join(_STOP_SECONDS * 2)
    if asking.is_alive():
        log.warning("library.watch_stop_abandoned", observers=len(watching))


def _let_go_late(attaching: asyncio.Future[tuple[BaseObserver, _Events] | None]) -> None:
    if attaching.cancelled() or attaching.exception() is not None:
        return
    late = attaching.result()
    if late is not None:
        threading.Thread(
            target=_let_go, args=([late[0]], [late[1]]), name="library-watch-late", daemon=True
        ).start()


WATCHER: Part[LibraryWatcher] = Part("watcher")
