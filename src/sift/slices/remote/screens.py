# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from sift.kernel.changes import RemoteAction
from sift.kernel.wiring import Part
from sift.slices.remote import tuning

Clock = Callable[[], float]


@dataclass(frozen=True, slots=True)
class Extras:
    repeat: str | None = None
    shuffle: bool | None = None
    loop_marks: int = 0
    qualities: tuple[str, ...] = ()
    quality: int | None = None
    favorite: bool | None = None
    count: int | None = None
    timer: int | None = None
    every_cell: bool = False
    cell_held: bool | None = None
    cell_muted: bool | None = None
    layouts: tuple[str, ...] = ()
    layout: int | None = None
    presets: tuple[str, ...] = ()
    cell_files: tuple[str | None, ...] = ()


NO_EXTRAS = Extras()


@dataclass(frozen=True, slots=True)
class Report:
    label: str
    surface: str
    app: bool
    playing: bool
    position: float
    length: float | None
    file: str | None
    volume: int
    muted: bool
    supports: frozenset[RemoteAction]
    acted_on: str | None
    cells: int
    focused: int | None
    extras: Extras = NO_EXTRAS


@dataclass(slots=True)
class Screen:
    user_id: str
    screen_id: str
    report: Report
    heard_at: float

    def position_at(self, now: float) -> float:
        report = self.report
        if not report.playing:
            return report.position
        carried = report.position + max(0.0, now - self.heard_at)
        return carried if report.length is None else min(carried, report.length)


SURFACES: dict[str, frozenset[RemoteAction]] = {
    "player": frozenset(action for action in RemoteAction if action.startswith("player.")),
    "theater": frozenset(action for action in RemoteAction if action.startswith("theater.")),
}


@dataclass(frozen=True, slots=True)
class Takes:
    low: float
    high: float
    whole: bool = True


_STATE = Takes(0, 1)
_STEP = Takes(1, tuning.LONGEST_STEP_SECONDS, whole=False)
_REPEAT = Takes(0, 2)
_CHOICE = Takes(0, tuning.MOST_CHOICES - 1)

VALUES: dict[RemoteAction, Takes | None] = {
    RemoteAction.PLAY_PAUSE: _STATE,
    RemoteAction.BACK: _STEP,
    RemoteAction.FORWARD: _STEP,
    RemoteAction.SEEK_TO: Takes(0, tuning.LONGEST_SECONDS, whole=False),
    RemoteAction.PREVIOUS: None,
    RemoteAction.NEXT: None,
    RemoteAction.VOLUME_TO: Takes(0, 100),
    RemoteAction.MUTE: _STATE,
    RemoteAction.FILL: _STATE,
    RemoteAction.FAVORITE: _STATE,
    RemoteAction.COUNT: None,
    RemoteAction.THEATER_PAUSE_ALL: _STATE,
    RemoteAction.THEATER_MUTE_ALL: _STATE,
    RemoteAction.THEATER_CELL: Takes(0, tuning.MOST_CELLS - 1),
    RemoteAction.THEATER_PREVIOUS: None,
    RemoteAction.THEATER_NEXT: None,
    RemoteAction.REPEAT: _REPEAT,
    RemoteAction.SHUFFLE: _STATE,
    RemoteAction.LOOP: None,
    RemoteAction.SAVE_LOOP: None,
    RemoteAction.CLIP: _STEP,
    RemoteAction.RANDOM: None,
    RemoteAction.QUALITY: _CHOICE,
    RemoteAction.CORNER: None,
    RemoteAction.THEATER_PAUSE: _STATE,
    RemoteAction.THEATER_MUTE: _STATE,
    RemoteAction.THEATER_BACK: _STEP,
    RemoteAction.THEATER_FORWARD: _STEP,
    RemoteAction.THEATER_SEEK_TO: Takes(0, tuning.LONGEST_SECONDS, whole=False),
    RemoteAction.THEATER_VOLUME_TO: Takes(0, 100),
    RemoteAction.THEATER_REPEAT: _REPEAT,
    RemoteAction.THEATER_SHUFFLE: _STATE,
    RemoteAction.THEATER_LOOP: None,
    RemoteAction.THEATER_SAVE_LOOP: None,
    RemoteAction.THEATER_RANDOM: None,
    RemoteAction.THEATER_QUALITY: _CHOICE,
    RemoteAction.THEATER_SOLO: None,
    RemoteAction.THEATER_TIMER: Takes(0, tuning.LONGEST_TIMER_SECONDS),
    RemoteAction.THEATER_EVERY_CELL: None,
    RemoteAction.THEATER_LAYOUT: _CHOICE,
    RemoteAction.THEATER_PRESET: _CHOICE,
    RemoteAction.THEATER_CORNER: None,
}

_SEEKS = frozenset({RemoteAction.SEEK_TO, RemoteAction.THEATER_SEEK_TO})

_CHOOSES_FROM: dict[RemoteAction, Callable[[Extras], tuple[str, ...]]] = {
    RemoteAction.QUALITY: lambda extras: extras.qualities,
    RemoteAction.THEATER_QUALITY: lambda extras: extras.qualities,
    RemoteAction.THEATER_LAYOUT: lambda extras: extras.layouts,
    RemoteAction.THEATER_PRESET: lambda extras: extras.presets,
}


def refusal(action: RemoteAction, value: float | None, screen: Screen) -> str | None:
    takes = VALUES[action]
    if takes is None:
        return None if value is None else "This control takes no value."
    if value is None or not math.isfinite(value):
        return "This control needs a value."
    if takes.whole and value != int(value):
        return "This control needs a whole number."
    high = takes.high
    if action in _SEEKS and screen.report.length is not None:
        high = min(high, screen.report.length)
    if action is RemoteAction.THEATER_CELL:
        high = min(high, screen.report.cells - 1)
    chooses = _CHOOSES_FROM.get(action)
    if chooses is not None:
        high = min(high, len(chooses(screen.report.extras)) - 1)
    if not takes.low <= value <= high:
        return "The value is out of range."
    return None


@dataclass(slots=True)
class _Bucket:
    tokens: float
    at: float


@dataclass(slots=True)
class Allowance:
    burst: int
    per_second: float
    clock: Clock = time.monotonic
    _held: dict[str, _Bucket] = field(default_factory=dict)

    def spend(self, user_id: str) -> float:
        now = self.clock()
        bucket = self._held.get(user_id)
        if bucket is None:
            bucket = self._held[user_id] = _Bucket(float(self.burst), now)
        bucket.tokens = min(float(self.burst), bucket.tokens + (now - bucket.at) * self.per_second)
        bucket.at = now
        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return 0.0
        return (1.0 - bucket.tokens) / self.per_second


@dataclass(frozen=True, slots=True)
class Hold:
    label: str
    at: float


class Screens:
    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._by_user: dict[str, dict[str, Screen]] = {}
        self._holds: dict[tuple[str, str], dict[str, Hold]] = {}
        self._quiet: dict[str, dict[str, float]] = {}
        self.commands = Allowance(tuning.COMMAND_BURST, tuning.COMMANDS_PER_SECOND, clock)
        self.reports = Allowance(tuning.REPORT_BURST, tuning.REPORTS_PER_SECOND, clock)

    def now(self) -> float:
        return self._clock()

    def _forget_the_silent(self) -> None:
        oldest = self._clock() - tuning.SCREEN_SECONDS
        for user_id in list(self._by_user):
            held = self._by_user[user_id]
            for screen_id in [key for key, one in held.items() if one.heard_at <= oldest]:
                del held[screen_id]
            if not held:
                del self._by_user[user_id]
        for key in list(self._holds):
            holds = self._holds[key]
            user = self._by_user.get(key[0], {})
            for controller in [name for name, one in holds.items() if one.at <= oldest]:
                del holds[controller]
            if not holds or key[1] not in user:
                del self._holds[key]
        for user_id in list(self._quiet):
            tabs = self._quiet[user_id]
            for tab in [key for key, at in tabs.items() if at <= oldest]:
                del tabs[tab]
            if not tabs:
                del self._quiet[user_id]

    def report(self, user_id: str, screen_id: str, report: Report) -> bool:
        self._forget_the_silent()
        now = self._clock()
        self.speak_up(user_id, screen_id)
        held = self._by_user.setdefault(user_id, {})
        before = held.get(screen_id)
        held[screen_id] = Screen(user_id, screen_id, report, now)
        if before is None and len(held) > tuning.MOST_SCREENS_PER_USER:
            quietest = min(held.values(), key=lambda one: one.heard_at)
            del held[quietest.screen_id]
        if before is None:
            return True
        expected = before.position_at(now)
        moved = abs(report.position - expected) > tuning.DRIFT_SECONDS
        same = _without_position(before.report) == _without_position(report)
        return moved or not same

    def hold(self, user_id: str, screen_id: str, controller: str, label: str) -> bool | None:
        if self.find(user_id, screen_id) is None:
            return None
        holds = self._holds.setdefault((user_id, screen_id), {})
        before = holds.get(controller)
        if before is None and len(holds) >= tuning.MOST_SCREENS_PER_USER:
            quietest = min(holds, key=lambda name: holds[name].at)
            del holds[quietest]
        holds[controller] = Hold(label, self._clock())
        return before is None or before.label != label

    def let_go(self, user_id: str, screen_id: str, controller: str) -> bool:
        holds = self._holds.get((user_id, screen_id))
        if holds is None or holds.pop(controller, None) is None:
            return False
        if not holds:
            del self._holds[(user_id, screen_id)]
        return True

    def controlled_by(self, user_id: str, screen_id: str) -> list[str]:
        self._forget_the_silent()
        holds = self._holds.get((user_id, screen_id), {})
        newest = sorted(holds.items(), key=lambda item: (-item[1].at, item[0]))
        return list(dict.fromkeys(one.label for _, one in newest))

    def withdraw(self, user_id: str, screen_id: str) -> bool:
        self._holds.pop((user_id, screen_id), None)
        held = self._by_user.get(user_id)
        if held is None or held.pop(screen_id, None) is None:
            return False
        if not held:
            del self._by_user[user_id]
        return True

    def keep_quiet(self, user_id: str, tab: str) -> bool:
        self._forget_the_silent()
        tabs = self._quiet.setdefault(user_id, {})
        news = tab not in tabs
        if news and len(tabs) >= tuning.MOST_SCREENS_PER_USER:
            del tabs[min(tabs, key=lambda key: tabs[key])]
        tabs[tab] = self._clock()
        return news

    def speak_up(self, user_id: str, tab: str) -> bool:
        tabs = self._quiet.get(user_id)
        if tabs is None or tabs.pop(tab, None) is None:
            return False
        if not tabs:
            del self._quiet[user_id]
        return True

    def not_offering(self, user_id: str) -> int:
        self._forget_the_silent()
        return len(self._quiet.get(user_id, {}))

    def of(self, user_id: str) -> list[Screen]:
        self._forget_the_silent()
        held = self._by_user.get(user_id, {})
        return sorted(held.values(), key=lambda one: (-one.heard_at, one.screen_id))

    def find(self, user_id: str, screen_id: str) -> Screen | None:
        self._forget_the_silent()
        return self._by_user.get(user_id, {}).get(screen_id)


def _without_position(report: Report) -> Report:
    return replace(report, position=0.0)


SCREENS: Part[Screens] = Part("remote_screens")
