# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import ast
import importlib
import re
import sys
import textwrap
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import cache, cached_property
from types import ModuleType
from typing import Any, NamedTuple

import pytest

import sift.main  # noqa: F401
from sift.kernel.jobs.quiet_hours import WHEN_PRESS, WHEN_QUIET
from sift.kernel.jobs.schedules import ScheduledTask, registered_schedules
from tests.gates.test_every_recurring_job_is_declared import (
    _THE_MECHANISM,
    _module_name,
    _source_root,
)
from tests.gates.test_no_dead_job_types import _BATCH_ENQUEUERS, _ENQUEUERS, _called_name

pytestmark = [pytest.mark.gate, pytest.mark.unit]

DOORS = _ENQUEUERS | {"settle_into"}

INSIDE_THE_DOORS = frozenset({_THE_MECHANISM, "kernel/jobs/job_context.py"})

SETTLES = frozenset({"settles_into", "fingerprints_settle_into", "regroup_settles_into"})

HANDED_ON = SETTLES | {"follow_on"}

ONE_FILE = "asset_id"

UNREAD = "a job type held in a variable"

ONLY_ON_WINDOWS = frozenset({"sift.slices.library_roots.native_watch"})


def _held_by(module: str) -> dict[str, Any]:
    if module in ONLY_ON_WINDOWS and sys.platform != "win32":
        return {}
    return dict(vars(importlib.import_module(module)))


class Decided(NamedTuple):
    why: str
    places: frozenset[str]


EXCEPTIONS: dict[str, Decided] = {
    "stash_box_sweep": Decided(
        "the stash-box sweep has a switch of its own and runs by itself only while that is on",
        frozenset(
            {
                "wiring/imports.py::_register_media",
                "wiring/products.py::_register_fingerprints",
            }
        ),
    ),
    "face_people_from_files": Decided(
        "the matching pass that follows an import of a face folder opens no file",
        frozenset({"slices/faces/jobs.py::_fingerprints_now"}),
    ),
    "older_files": Decided(
        "a task whose When is As files are imported takes up the older files that lack its work;"
        " a task that only runs when pressed takes up none",
        frozenset(
            {
                "wiring/catch_up.py::catch_up",
                "wiring/products.py::fetched",
                "wiring/reactions.py::_schedules",
            }
        ),
    ),
}

IMPORTS_FILES: dict[str, frozenset[str]] = {
    "extra_copies": frozenset(
        {"wiring/imports.py::_register_library", "wiring/imports.py::_register_media"}
    ),
    "library_reconcile": frozenset({"slices/library_roots/watcher.py::_catch_up"}),
    "probe": frozenset(
        {
            "slices/library_roots/canceling.py::_probes_asked_again",
            "slices/library_roots/scan_pass.py::hand_out",
        }
    ),
    "read_unread": frozenset({"wiring/catch_up.py::_files_owed_a_read"}),
    "scan": frozenset(
        {
            "slices/library_roots/jobs.py::_ask_for_catch_up_scans",
            "slices/library_roots/jobs.py::scan_everything",
            "slices/library_roots/watcher.py::_scan",
            "wiring/file_actions.py::_folder_arrived",
            "wiring/machine.py::_scan",
        }
    ),
    "stash_arrived": frozenset(
        {"wiring/imports.py::_register_media", "wiring/products.py::_register_fingerprints"}
    ),
}

SAME_PASS_GOES_ON: dict[str, frozenset[str]] = {
    "face_remeasure": frozenset({"slices/faces/jobs.py::remeasure"}),
    "face_sweep": frozenset({"slices/faces/jobs.py::sweep"}),
    "fingerprint_stash_box": frozenset({"slices/media_jobs/fingerprints.py::_after_the_page"}),
    "fts_reindex": frozenset({"slices/search/jobs.py::reindex"}),
    "keep_probes": frozenset({"slices/media_jobs/probing.py::keep_probes"}),
    "reclassify": frozenset({"slices/media_jobs/corrections.py::reclassify"}),
    "reidentify": frozenset({"slices/media_jobs/corrections.py::reidentify"}),
    "semantic_switch": frozenset(
        {
            "slices/semantic/jobs.py::_conclude",
            "slices/semantic/jobs.py::carry_on",
            "slices/semantic/jobs.py::resume",
        }
    ),
    "stash_box_sweep": frozenset({"slices/stash_boxes/jobs.py::sweep"}),
}

LOSES_NOTHING: dict[str, Decided] = {
    "dedup_scan": Decided(
        "adds pairs to look at; an answered pair keeps its answer",
        frozenset(
            {"wiring/imports.py::_register_media", "wiring/products.py::_register_fingerprints"}
        ),
    ),
    "face_box_questions": Decided(
        "adds questions, none about a Person somebody refused",
        frozenset(
            {
                "wiring/catch_up.py::_recognition_owed",
                "wiring/downloads.py::_build_stash_boxes_and_writers",
            }
        ),
    ),
    "face_floor": Decided(
        "a face somebody named stays where the new scan finds none",
        frozenset({"wiring/catch_up.py::_recognition_owed"}),
    ),
    "face_people_from_files": Decided(
        "names only faces nobody is named on, passes refusals over, and has an Undo",
        frozenset(
            {
                "slices/faces/jobs.py::scan",
                "slices/faces/router_setup.py::import_pack",
                "slices/faces/service_subscriptions.py::check",
                "wiring/reactions.py::_features",
            }
        ),
    ),
    "face_regroup": Decided(
        "leaves a group made by hand",
        frozenset(
            {
                "slices/faces/jobs.py::rematch",
                "slices/faces/jobs.py::scan",
                "slices/faces/jobs.py::sweep",
            }
        ),
    ),
    "face_rematch": Decided(
        "takes back only names Sift gave, each with an Undo",
        frozenset(
            {
                "composition.py::hold",
                "slices/faces/evidence.py::teach",
                "slices/faces/evidence.py::unteach",
                "slices/faces/jobs.py::people_from_files",
                "slices/faces/jobs.py::remeasure",
                "slices/faces/jobs.py::starters",
                "slices/faces/jobs.py::sweep",
                "slices/faces/jobs_agree.py::register_agreeing",
                "slices/faces/names_on_files.py::pictures_back",
                "slices/faces/queue.py::reverse",
                "slices/faces/router_answers.py::accept_faces",
                "slices/faces/router_answers.py::confirm_groups",
                "slices/faces/router_answers.py::confirm_look_alikes",
                "slices/faces/router_answers.py::confirm_matches",
                "slices/faces/router_answers.py::name_faces",
                "slices/faces/router_faces.py::confirm_face",
                "slices/faces/router_setup.py::make_person_from_fingerprints",
                "slices/faces/service.py::claim_for",
                "slices/faces/service.py::merged",
            }
        ),
    ),
    "face_remeasure": Decided(
        "a face somebody named and a picture somebody gave stay without their stored picture",
        frozenset(
            {
                "slices/faces/jobs.py::fetch_weights",
                "wiring/catch_up.py::_recognition_owed",
                "wiring/reactions.py::_features",
            }
        ),
    ),
    "face_whole_picture": Decided(
        "a face somebody named stays where the new scan finds none",
        frozenset({"wiring/catch_up.py::_recognition_owed"}),
    ),
    "fingerprint_stash_box": Decided(
        "writes fingerprints anew; a file it can't read keeps the ones it had",
        frozenset({"slices/media_jobs/probing.py::_ask_for_the_skipped_fingerprints"}),
    ),
    "fts_reindex": Decided(
        "writes the search index anew",
        frozenset(
            {
                "slices/search/reindex.py::renamed",
                "slices/search/service.py::remember",
                "wiring/searching.py::build_search",
            }
        ),
    ),
    "keep_probes": Decided(
        "writes a file's technical details anew", frozenset({"wiring/catch_up.py::_rows_owed"})
    ),
    "loop_stills": Decided(
        "adds the pictures of Loops that have none", frozenset({"wiring/catch_up.py::_rows_owed"})
    ),
    "photo_sets_floor": Decided(
        "leaves a Photo Set somebody made or changed", frozenset({"wiring/catch_up.py::_rows_owed"})
    ),
    "rebuild_previews": Decided(
        "makes the new clip before it removes the old one",
        frozenset({"wiring/catch_up.py::_rows_owed"}),
    ),
    "reclassify": Decided(
        "writes whether a file is a photo or a video anew",
        frozenset(
            {
                "slices/media_jobs/probing.py::_sent_back_to_the_classifier",
                "wiring/catch_up.py::_rows_owed",
            }
        ),
    ),
    "reidentify": Decided(
        "leaves a file whose size or date changed to a scan",
        frozenset({"wiring/catch_up.py::_files_owed_a_read"}),
    ),
    "semantic_whole_picture": Decided(
        "describes a photo anew from the file", frozenset({"wiring/catch_up.py::_recognition_owed"})
    ),
    "suggestion_scan": Decided(
        "passes over what somebody took off, unticked or deleted, and has an Undo",
        frozenset(
            {
                "wiring/imports.py::_register_library",
                "wiring/imports.py::_register_media",
                "wiring/reactions.py::_features",
                "wiring/understanding.py::_build_faces",
            }
        ),
    ),
}

NOT_A_LIBRARY_PASS: dict[str, str] = {
    "audio_fingerprint": "one file's music, asked for as that file is read",
    "compress": "the files a person chose to compress",
    "delete_people": "the rest of a delete a person pressed",
    "delete_sites": "the rest of a delete a person pressed",
    "download": "one address a person gave",
    "face_starters": "pictures of People from stash-boxes, none of them library files",
    "face_subscription_check": "one address's check for a newer file",
    "face_subscriptions": "the addresses a person subscribed to",
    "identify_file": "one file's faces, description and watermark, asked for as that file is read",
    "import": "one file a person added",
    "merge_people": "the rest of a merge a person pressed",
    "merge_sites": "the rest of a merge a person pressed",
    "merge_songs": "the rest of a merge a person pressed",
    "messages_added": "a message to guests about what was shared",
    "messages_prune": "old messages",
    "organize_move_files": "the files of one move or one rule a person made",
    "performance_benchmark": "a measure of this device and its storage",
    "photo_sets_fill": "the rest of a Photo Set a person created",
    "photo_sets_finish_deleting": "the rest of a delete a person pressed",
    "quarantine_prune": "quarantined files past the days a person set",
    "remux": "one video somebody is playing",
    "scan_count": "the count of one scan already asked for",
    "search_events_prune": "old searches",
    "selections_prune": "old selections",
    "semantic_clear": "the rows of models the library no longer uses",
    "semantic_fetch_models": "a download of models",
    "semantic_switch_check": "a look at whether a change of models has finished",
    "stash_box_creator_picture": "one creator's picture",
    "stash_box_link_invented": "People and Sites a stash-box named, once for each stash-box",
    "stash_box_scan": "one file's question to the stash-boxes",
    "undo_swap": "the rest of an Undo a person pressed",
    "unplayed_copies": "playback copies nobody played",
    "update_check": "one question about a new version",
}

READ_ELSEWHERE: dict[str, str] = {
    "kernel/jobs/clock.py::ensure": "the scheduled tasks, each read from its declaration",
    "slices/faces/jobs.py::regroup": "settles_into, read where it is handed over",
    "slices/importing/jobs.py::_again_behind_the_benchmark": "the run that asks, queued again",
    "slices/importing/jobs.py::_take_over_coming": "file work already waiting, joined to a run",
    "slices/importing/jobs.py::ask_next": "the next page of the run that asks",
    "slices/importing/jobs.py::build_file": "each product's settles_into, read where it is declared",
    "slices/importing/jobs.py::hand_out": "the files of one page of the run that asks",
    "slices/importing/older.py::take_up": "the run older_files starts, one of the exceptions",
    "slices/library_roots/jobs.py::_ask_for_what_settles": "settles_into, read where it is handed over",
    "slices/media_jobs/fingerprints.py::_after_the_page": "settles_into, read where it is handed over",
    "slices/media_jobs/fingerprints.py::fingerprint_arrival": (
        "settles_into, read where it is handed over"
    ),
    "slices/media_jobs/fingerprints.py::fingerprint_stash_box": (
        "settles_into, read where it is handed over"
    ),
    "slices/media_jobs/probing.py::_enqueue_children": "one file's own work, as that file is read",
    "slices/media_jobs/probing.py::_settle": "settles_into, read where it is handed over",
    "slices/media_jobs/sprites.py::sprite": "settles_into, read where it is handed over",
    "slices/media_jobs/thumbnails.py::thumbnail": "settles_into, read where it is handed over",
    "slices/search/reindex.py::queue_many": "the files whose text just changed, by name",
    "slices/semantic/jobs.py::describe": "settles_into, read where it is handed over",
    "slices/swap/leftovers.py::queue_again": "the tasks an Undo took back, file by file",
    "wiring/products.py::_build_song_names": "handed over as _enqueue, read where that is called",
}

WHAT_TO_DO = """
These start a pass over the whole library that nobody pressed, and nobody has checked that they
lose nothing.

A pass may start by itself when it destroys nothing a person decided or typed, and what it changes
can be undone: a name on a face, a refusal, a Tag, a rating, a Photo Set they changed. What Sift
worked out by itself and works out again is not lost. Read every write and every delete of the
pass. Mend what loses something, with a test that is red without the mend, and add the pass to
LOSES_NOTHING with what it was checked for. A pass that cannot be mended waits for a press: say the
count of what is owed beside the task's Run now, and queue it there, with requested_by=viewer.id.

Work on one file as it is imported is fine: name the file in the payload, as "asset_id". A job
that is no pass over the library goes in NOT_A_LIBRARY_PASS, with what it works on. A job type
held in a variable is named where it is queued, or handed over as settles_into.

  """


@dataclass(frozen=True, order=True)
class Start:
    job_type: str
    place: str
    line: int = field(default=0, compare=False)
    through: str = field(default="", compare=False)

    def __str__(self) -> str:
        where, _, function = self.place.partition("::")
        line = f":{self.line}" if self.line else ""
        through = f", through {self.through}" if self.through else ""
        return f"{self.job_type}, from {where}{line} ({function}){through}"


class Asked(NamedTuple):
    start: Start
    call: ast.Call
    for_one_file: bool | None


class Asker(NamedTuple):
    place: str
    asked_by: str | None
    job_types: frozenset[str]


Pointer = tuple[str, str]
Function = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
Loop = ast.For | ast.AsyncFor | ast.While | ast.ListComp | ast.GeneratorExp


def _parameters(made: Function) -> list[ast.arg]:
    return [*made.args.posonlyargs, *made.args.args, *made.args.kwonlyargs]


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((one.value for one in call.keywords if one.arg == name), None)


def _door_and_arguments(call: ast.Call) -> tuple[str, list[ast.expr]]:
    called, arguments = _called_name(call), list(call.args)
    if called == "partial" and arguments and isinstance(arguments[0], ast.Attribute):
        return arguments[0].attr, arguments[1:]
    return called or "", arguments


class Module:
    def __init__(self, where: str, source: str, name: str | None = None) -> None:
        self.where = where
        self.name = name
        self.tree = ast.parse(source)
        self.nodes = list(ast.walk(self.tree))

    @cached_property
    def above(self) -> dict[ast.AST, ast.AST]:
        return {child: node for node in self.nodes for child in ast.iter_child_nodes(node)}

    @cached_property
    def names(self) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for node in self.nodes:
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sift."):
                held = _held_by(str(node.module))
                found |= {one.asname or one.name: held.get(one.name) for one in node.names}
        return found | (_held_by(self.name) if self.name else {})

    @cached_property
    def imported(self) -> dict[str, Pointer]:
        return {
            one.asname or one.name: (node.module, one.name)
            for node in self.nodes
            if isinstance(node, ast.ImportFrom) and node.module
            for one in node.names
        }

    def points_at(self, node: ast.Name | ast.Attribute) -> Pointer:
        if isinstance(node, ast.Name):
            return self.imported.get(node.id, (self.name or "", node.id))
        held = self.means(node.value)
        return (held.__name__ if isinstance(held, ModuleType) else "", node.attr)

    def means(self, node: ast.expr) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return self.names.get(node.id)
        if isinstance(node, ast.Attribute):
            return getattr(self.means(node.value), node.attr, None)
        return None

    def around(self, node: ast.AST) -> Iterator[ast.AST]:
        while node in self.above:
            node = self.above[node]
            yield node

    def functions(self, node: ast.AST) -> list[Function]:
        return [one for one in self.around(node) if isinstance(one, Function)]

    def place(self, node: ast.AST) -> str:
        named = [one.name for one in self.functions(node) if not isinstance(one, ast.Lambda)]
        return f"{self.where}::{named[0] if named else 'the module'}"

    def parameter(self, node: ast.AST, name: str) -> ast.arg | None:
        handed = [one for made in self.functions(node) for one in _parameters(made)]
        return next((one for one in handed if one.arg == name), None)

    def pressed(self, call: ast.Call, keyword: str = "requested_by") -> bool:
        who = _keyword(call, keyword)
        if isinstance(who, ast.Name):
            handed = self.parameter(call, who.id)
            return bool(handed and handed.annotation and ast.unparse(handed.annotation) == "str")
        return isinstance(who, ast.Attribute) and who.attr == "id"

    def job_types(self, node: ast.expr) -> list[str]:
        if isinstance(node, ast.Tuple | ast.List):
            return [one for each in node.elts for one in self.job_types(each)]
        if isinstance(node, ast.Subscript) and isinstance(self.means(node.value), Mapping):
            return [
                one if isinstance(one, str) else UNREAD for one in self.means(node.value).values()
            ]
        value = self.means(node)
        return [value] if isinstance(value, str) else [UNREAD]

    def names_one_file(self, payload: ast.expr | None) -> bool | None:
        if isinstance(payload, ast.IfExp):
            both = {self.names_one_file(payload.body), self.names_one_file(payload.orelse)}
            return both.pop() if len(both) == 1 else False
        if isinstance(payload, ast.ListComp):
            return self.names_one_file(payload.elt)
        if isinstance(payload, ast.Dict):
            return ONE_FILE in {self.means(key) for key in payload.keys if key is not None}
        if payload is None or isinstance(payload, ast.Constant):
            return False
        return None

    def hands_out_many(self, call: ast.Call, door: str) -> bool:
        around: list[ast.AST] = []
        for one in self.around(call):
            if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
                if any(handed.arg == "context" for handed in _parameters(one)):
                    return False
                break
            around.append(one)
        return door in _BATCH_ENQUEUERS or any(isinstance(one, Loop) for one in around)


class Reading:
    def __init__(self, modules: Iterable[Module]) -> None:
        self.modules = tuple(modules)
        self.by_name = {module.name: module for module in self.modules}
        self.asked = {module.where: list(self._asked(module)) for module in self.modules}
        self.file_work = {
            one.start.job_type
            for found in self.asked.values()
            for one in found
            if one.for_one_file and one.start.job_type != UNREAD
        }
        self.askers = dict(self._askers())
        called = {name for _, name in self.askers}
        self.called = called | {
            alias
            for module in self.modules
            for alias, (_, name) in module.imported.items()
            if name in called
        }

    def _asked(self, module: Module) -> Iterator[Asked]:
        for call in module.nodes:
            if not isinstance(call, ast.Call):
                continue
            door, arguments = _door_and_arguments(call)
            if door not in DOORS or not arguments:
                continue
            payload = arguments[1] if len(arguments) > 1 else _keyword(call, "payload")
            one_file = module.names_one_file(payload)
            if one_file is not False and module.hands_out_many(call, door):
                one_file = False
            for job_type in module.job_types(arguments[0]):
                yield Asked(Start(job_type, module.place(call), call.lineno), call, one_file)

    def _is_a_pass(self, asked: Asked) -> bool:
        if asked.for_one_file is None:
            return asked.start.job_type not in self.file_work
        return not asked.for_one_file

    def _defined(self, pointer: Pointer) -> Pointer:
        while (module := self.by_name.get(pointer[0])) and pointer[1] in module.imported:
            pointer = module.imported[pointer[1]]
        return pointer

    def _askers(self) -> Iterator[tuple[Pointer, Asker]]:
        for module in self.modules:
            for made in module.tree.body:
                if (
                    not isinstance(made, ast.FunctionDef | ast.AsyncFunctionDef)
                    or made.name.startswith("_")
                    or not any(one.arg == "queue" for one in _parameters(made))
                ):
                    continue
                found = [
                    one
                    for one in self.asked[module.where]
                    if one.start.place == f"{module.where}::{made.name}"
                    and not module.pressed(one.call)
                    and self._is_a_pass(one)
                ]
                if found:
                    who = _keyword(found[0].call, "requested_by")
                    yield (
                        (module.name or "", made.name),
                        Asker(
                            found[0].start.place,
                            who.id if isinstance(who, ast.Name) else None,
                            frozenset(one.start.job_type for one in found),
                        ),
                    )

    def starts(self, module: Module) -> Iterator[Start]:
        answered_for = {one.place for one in self.askers.values()}
        for one in self.asked.get(module.where) or self._asked(module):
            if (
                not module.pressed(one.call)
                and self._is_a_pass(one)
                and one.start.place not in answered_for
            ):
                yield one.start
        for node in module.nodes:
            if isinstance(node, ast.Call):
                yield from self._handed_on(module, node)
            elif isinstance(node, ast.Name | ast.Attribute) and isinstance(node.ctx, ast.Load):
                yield from self._through_an_asker(module, node)
                yield from self._through_a_door_given_away(module, node)

    def _handed_on(self, module: Module, call: ast.Call) -> Iterator[Start]:
        for keyword in call.keywords:
            if keyword.arg not in HANDED_ON:
                continue
            value = keyword.value
            if (
                isinstance(value, ast.Name)
                and value.id in HANDED_ON
                and module.parameter(call, value.id)
            ):
                continue
            for job_type in module.job_types(value):
                if keyword.arg in SETTLES or job_type not in self.file_work:
                    yield Start(job_type, module.place(call), value.lineno)

    def _through_an_asker(self, module: Module, node: ast.Name | ast.Attribute) -> Iterator[Start]:
        if (node.id if isinstance(node, ast.Name) else node.attr) not in self.called:
            return
        asker = self.askers.get(self._defined(module.points_at(node)))
        if asker is None:
            return
        call = module.above[node]
        if (
            asker.asked_by is not None
            and isinstance(call, ast.Call)
            and call.func is node
            and module.pressed(call, asker.asked_by)
        ):
            return
        for job_type in asker.job_types:
            yield Start(job_type, module.place(node), node.lineno, asker.place)

    def _through_a_door_given_away(
        self, module: Module, node: ast.Name | ast.Attribute
    ) -> Iterator[Start]:
        if not isinstance(node, ast.Attribute) or node.attr not in DOORS:
            return
        call = module.above[node]
        if isinstance(call, ast.Call) and (
            call.func is node or _door_and_arguments(call)[0] == node.attr
        ):
            return
        yield Start(UNREAD, module.place(node), node.lineno)


def timed(tasks: Iterable[ScheduledTask]) -> Iterator[Start]:
    for task in tasks:
        if task.every is not None and task.when_default != WHEN_PRESS:
            yield Start(str(task.job_type), f"the schedule::{task.id}")


@cache
def the_tree() -> Reading:
    root = _source_root()
    sources = {
        path: path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.py"))
        if "tests" not in path.parts
        and not (where := path.relative_to(root).as_posix()).startswith("testing/")
        and where not in INSIDE_THE_DOORS
    }

    def read(words: Iterable[str]) -> Reading:
        mentioned = re.compile(rf"\b(?:{'|'.join(sorted(words))})\b")
        return Reading(
            Module(
                path.relative_to(root).as_posix(),
                source,
                _module_name(path).removesuffix(".__init__"),
            )
            for path, source in sources.items()
            if path.name == "__init__.py" or mentioned.search(source)
        )

    doors = DOORS | HANDED_ON
    return read(doors | read(doors).called)


@cache
def every_start() -> frozenset[Start]:
    tree = the_tree()
    found = {one for module in tree.modules for one in tree.starts(module)}
    return frozenset(found | set(timed(registered_schedules().values())))


def places_allowed(job_type: str) -> frozenset[str]:
    return frozenset().union(
        *(table[job_type].places for table in (EXCEPTIONS, LOSES_NOTHING) if job_type in table),
        *(table.get(job_type, ()) for table in (IMPORTS_FILES, SAME_PASS_GOES_ON)),
    )


def refused(starts: Iterable[Start]) -> list[str]:
    return [
        str(one)
        for one in sorted(starts)
        if one.job_type not in NOT_A_LIBRARY_PASS
        and one.place not in (READ_ELSEWHERE if one.job_type == UNREAD else ())
        and one.place not in places_allowed(one.job_type)
    ]


@pytest.mark.regression
def test_a_pass_nobody_pressed_is_one_that_loses_nothing() -> None:
    unasked = refused(every_start())
    assert not unasked, WHAT_TO_DO + "\n  ".join(unasked) + "\n"


def test_every_entry_still_starts_something() -> None:
    found = {(one.job_type, one.place) for one in every_start()}
    types = {job_type for job_type, _ in found}
    listed = {
        (job_type, place)
        for table in (
            {job_type: one.places for job_type, one in EXCEPTIONS.items()},
            IMPORTS_FILES,
            SAME_PASS_GOES_ON,
            {job_type: one.places for job_type, one in LOSES_NOTHING.items()},
            {UNREAD: frozenset(READ_ELSEWHERE)},
        )
        for job_type, places in table.items()
        for place in places
    }
    gone = [f"{job_type}, from {place}" for job_type, place in sorted(listed - found)]
    gone += sorted(set(NOT_A_LIBRARY_PASS) - types)
    assert not gone, "nothing starts these by itself any more; take them off the lists:\n  " + (
        "\n  ".join(gone)
    )


def planted(source: str) -> list[str]:
    return refused(the_tree().starts(Module("wiring/planted.py", textwrap.dedent(source))))


SETTLED = {
    "the settle a scan asks for": """
        from sift.slices import library_roots
        from sift.slices.faces.jobs import FACE_SWEEP

        def build(service):
            library_roots.register_handlers(service=service, settles_into=(FACE_SWEEP,))
    """,
    "the settle a product asks for": """
        from sift.slices import importing
        from sift.slices.faces.jobs import FACE_SWEEP

        def build(products):
            products.register(importing.Product(key="faces", settles_into=(FACE_SWEEP,)))
    """,
    "the settle the fingerprints ask for": """
        from sift.slices import media_jobs
        from sift.slices.faces.jobs import FACE_SWEEP

        def build(settings):
            media_jobs.register_handlers(fingerprints_settle_into=[FACE_SWEEP])
    """,
    "a settle handed on as a call": """
        from functools import partial
        from sift.slices.faces.jobs import FACE_SWEEP

        def build(queue, writer):
            writer(people_filed=partial(queue.settle_into, [FACE_SWEEP]))
    """,
    "the end of a job": """
        from sift.slices.faces.jobs import FACE_SWEEP

        async def finished(context):
            await context.set_progress(1.0)
            await context.queue.enqueue_when_settled(FACE_SWEEP)
    """,
    "a job under another job": """
        from sift.slices.faces.jobs import FACE_SWEEP

        async def finished(context):
            await context.enqueue_child(FACE_SWEEP, {"offset": 0, "queued": 0})
    """,
    "the work that follows each file": """
        from sift.slices import media_jobs
        from sift.slices.faces.jobs import FACE_SWEEP

        def build(settings):
            media_jobs.register_handlers(settings=settings, follow_on=(FACE_SWEEP,))
    """,
}

ASKED_AT_BOOT = {
    "a pass": """
        from sift.slices.faces.jobs import FACE_SWEEP

        async def catch_up(queue):
            await queue.enqueue(FACE_SWEEP, {"offset": 0, "queued": 0}, dedupe=True)
    """,
    "a pass nobody is named for": """
        from sift.slices.faces.jobs import FACE_SWEEP

        async def catch_up(queue, by: str | None = None):
            await queue.enqueue(FACE_SWEEP, {"offset": 0}, requested_by=by)
    """,
    "a pass over every file, file by file": """
        from sift.slices import faces

        async def catch_up(queue, content):
            async for asset_id in content.every_file():
                await queue.enqueue(faces.FACE_SCAN, {"asset_id": asset_id})
    """,
    "every file in one write": """
        from sift.slices import faces

        async def catch_up(queue, files):
            await queue.enqueue_many(faces.FACE_SCAN, [{"asset_id": one} for one in files])
    """,
}

MOVED_VERSION = {
    "asked for outright": """
        from sift.slices import media_jobs

        async def owed(queue, content):
            if await content.pictures_of_version() < media_jobs.PICTURE_VERSION:
                await queue.enqueue_when_settled(media_jobs.REBUILD_THUMBNAILS)
    """,
    "asked for with the reason in the payload": """
        from sift.slices import faces
        from sift.slices.faces.jobs import FACE_SWEEP

        async def owed(queue, service):
            if await service.scanned_by_version() != faces.SCAN_VERSION:
                await queue.enqueue(FACE_SWEEP, {"force": True, "offset": 0})
    """,
}


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(source, id=f"{kind}: {name}")
        for kind, cases in (
            ("settle", SETTLED),
            ("boot", ASKED_AT_BOOT),
            ("version", MOVED_VERSION),
        )
        for name, source in cases.items()
    ],
)
def test_a_pass_nobody_pressed_is_refused(source: str) -> None:
    (said,) = planted(source)
    job_type, _, place = said.partition(", from ")
    assert job_type in {"face_sweep", "face_scan", "rebuild_thumbnails"}
    assert place.startswith("wiring/planted.py:")


def test_a_pass_asked_for_through_the_function_that_asks_is_refused_where_it_is_called() -> None:
    assert planted("""
        from sift.slices import importing
        from sift.slices.faces.jobs import ask_for_fingerprints, ask_for_grouping

        async def catch_up(queue):
            await ask_for_grouping(queue, full=True)
            await ask_for_fingerprints(queue)
            await importing.ask_for_older_files(queue)
    """) == [
        "face_people_from_files, from wiring/planted.py:7 (catch_up),"
        " through slices/faces/jobs.py::ask_for_fingerprints",
        "face_regroup, from wiring/planted.py:6 (catch_up),"
        " through slices/faces/jobs.py::ask_for_grouping",
        "older_files, from wiring/planted.py:8 (catch_up), through slices/importing/older.py::ask",
    ]


def test_a_start_this_cannot_read_is_refused() -> None:
    assert planted("""
        async def catch_up(queue, passes):
            for job_type in passes:
                await queue.enqueue_when_settled(job_type)

        def build(queue, service):
            service.ask = queue.enqueue
    """) == [
        f"{UNREAD}, from wiring/planted.py:7 (build)",
        f"{UNREAD}, from wiring/planted.py:4 (catch_up)",
    ]


def test_a_pass_put_on_a_clock_is_refused_until_a_person_sets_the_clock() -> None:
    nightly = ScheduledTask(
        id="nightly-faces",
        title="Check every file for faces",
        explain="Checks every file for faces.",
        job_type="face_sweep",
        when_default=WHEN_QUIET,
        every=lambda _values: 86_400,
    )
    assert refused(timed([nightly])) == ["face_sweep, from the schedule (nightly-faces)"]
    assert not refused(timed([replace(nightly, when_default=WHEN_PRESS)]))


@pytest.mark.parametrize("job_type", sorted(EXCEPTIONS))
def test_an_exception_passes_where_it_was_decided_and_nowhere_else(job_type: str) -> None:
    decided = EXCEPTIONS[job_type]
    assert decided.places <= {one.place for one in every_start() if one.job_type == job_type}
    assert not refused(Start(job_type, place) for place in decided.places)
    assert refused([Start(job_type, "wiring/planted.py::catch_up")])


def test_a_press_and_the_work_of_one_file_pass() -> None:
    assert not planted("""
        from sift.slices import faces
        from sift.slices.faces.jobs import FACE_SWEEP

        async def run_now(queue, viewer):
            await queue.enqueue(FACE_SWEEP, {"offset": 0}, requested_by=viewer.id)

        async def pressed(queue, *, presser: str):
            await queue.enqueue_when_settled(FACE_SWEEP, requested_by=presser)

        async def imported(context, asset_id):
            await context.enqueue_child(faces.FACE_SCAN, {"asset_id": asset_id})

        async def handed_out(context, files):
            for asset_id in files:
                await context.enqueue_child(faces.FACE_SCAN, {"asset_id": asset_id})
    """)


def test_what_only_windows_can_load_is_passed_over_elsewhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (only,) = ONLY_ON_WINDOWS
    monkeypatch.setitem(sys.modules, only, None)
    monkeypatch.setattr(sys, "platform", "linux")
    assert _held_by(only) == {}
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(ImportError):
        _held_by(only)
