# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import importlib
import re
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.jobs.worker_pool import registered_job_names
from sift.main import create_app

pytestmark = pytest.mark.gate


def _source_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "src" / "sift"
        if candidate.is_dir():
            return candidate
    raise AssertionError("could not find src/sift from the test file")


def declared_constants(source: str) -> list[str]:
    tree = ast.parse(source)
    names: list[str] = []
    for statement in tree.body:
        if not isinstance(statement, ast.Assign):
            continue
        if not isinstance(statement.value, ast.Constant) or not isinstance(
            statement.value.value, str
        ):
            continue
        for target in statement.targets:
            if isinstance(target, ast.Name) and target.id.isupper() and target.id[0] != "_":
                names.append(target.id)
    return names


def uses(name: str, source: str) -> int:
    read = re.compile(rf"(?<![.\w]){re.escape(name)}\b")
    defines = re.compile(rf"^\s*{re.escape(name)}\s*(?::[^=]+)?=(?!=)")
    return sum(len(read.findall(line)) for line in source.splitlines() if not defines.match(line))


def _uses_in_tree(name: str, tree: Path, exclude: Path) -> int:
    return sum(
        uses(name, path.read_text(encoding="utf-8"))
        for path in tree.rglob("*.py")
        if path != exclude
    )


@pytest.mark.regression
def test_every_declared_job_type_is_used_somewhere() -> None:
    root = _source_root()
    dead: list[str] = []
    for module in sorted(root.glob("slices/*/jobs.py")):
        source = module.read_text(encoding="utf-8")
        for name in declared_constants(source):
            if uses(name, source) == 0 and _uses_in_tree(name, root, exclude=module) == 0:
                dead.append(f"{module.relative_to(root)}: {name}")

    assert not dead, (
        "these job types are declared and then never registered, enqueued or referred to. They "
        "describe work Sift does not do: " + ", ".join(dead)
    )


def test_the_check_sees_a_public_constant_and_skips_a_private_one() -> None:
    source = textwrap.dedent("""
        SCAN = "scan"
        WATCH = "watch"
        _COOKIE_FILENAME = "cookies.txt"
        RETRIES = 3
    """)
    assert declared_constants(source) == ["SCAN", "WATCH"]


def test_a_declaration_is_never_counted_as_a_use() -> None:
    declaring = textwrap.dedent("""
        WATCH = "watch"
    """)
    assert uses("WATCH", declaring) == 0

    an_enum_member_elsewhere = textwrap.dedent("""
        class Origin(StrEnum):
            SCAN = "scan"
            WATCH = "watch"
    """)
    assert uses("WATCH", an_enum_member_elsewhere) == 0


_ENQUEUERS = frozenset(
    {
        "enqueue",
        "enqueue_child",
        "enqueue_children",
        "enqueue_many",
        "enqueue_when_settled",
        "_enqueue",
    }
)

_WIRING_KEYWORDS = frozenset({"follow_on", "settles_into", "also_if_asked"})

_BATCH_ENQUEUERS = frozenset({"enqueue_children", "_enqueue_children", "enqueue_many"})

_SCHEDULERS = frozenset({"ScheduledTask"})
_SCHEDULE_KEYWORD = "job_type"

_REGISTRARS = frozenset({"register_handler"})

NOT_ENQUEUED_BY_SIFT: dict[str, str] = {
    "CLEAR_GONE": "Maintenance's Delete enqueues it by the name its tidying gives (`tidy.job_of`)",
    "DELETE_PEOPLE": "the delete press enqueues it by the kind deleted (`deleting_task._TYPES`)",
    "DELETE_SITES": "the delete press enqueues it by the kind deleted (`deleting_task._TYPES`)",
    "MERGE_PEOPLE": "the merge press enqueues it by the kind merged (`merge_task._TYPES`)",
    "MERGE_SITES": "the merge press enqueues it by the kind merged (`merge_task._TYPES`)",
}

NOT_CLAIMED_AT_BOOT: dict[str, str] = {}


def _first_argument_names(source: str, called: frozenset[str] | set[str]) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        function = node.func
        name = (
            function.attr
            if isinstance(function, ast.Attribute)
            else function.id
            if isinstance(function, ast.Name)
            else None
        )
        if name not in called:
            continue
        first = node.args[0]
        if isinstance(first, ast.Name):
            found.add(first.id)
        elif isinstance(first, ast.Attribute):
            found.add(first.attr)
    return found


def _batched_names(source: str) -> set[str]:
    tree = ast.parse(source)
    calls = {_called_name(node) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    if not calls & _BATCH_ENQUEUERS:
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Tuple) or len(node.elts) != 2:
            continue
        first = node.elts[0]
        if isinstance(first, ast.Name):
            found.add(first.id)
        elif isinstance(first, ast.Attribute):
            found.add(first.attr)
    return found


def _called_name(call: ast.Call) -> str | None:
    function = call.func
    if isinstance(function, ast.Attribute):
        return function.attr
    if isinstance(function, ast.Name):
        return function.id
    return None


def _wired_through_keywords(source: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg == _SCHEDULE_KEYWORD and _called_name(node) in _SCHEDULERS:
                carried = keyword.value
                if isinstance(carried, ast.Name):
                    found.add(carried.id)
                elif isinstance(carried, ast.Attribute):
                    found.add(carried.attr)
                continue
            if keyword.arg not in _WIRING_KEYWORDS:
                continue
            listed = keyword.value
            if not isinstance(listed, ast.Tuple | ast.List):
                continue
            for item in listed.elts:
                if isinstance(item, ast.Name):
                    found.add(item.id)
                elif isinstance(item, ast.Attribute):
                    found.add(item.attr)
    return found


def _across_the_tree(root: Path, called: frozenset[str] | set[str]) -> set[str]:
    found: set[str] = set()
    for path in root.rglob("*.py"):
        if "tests" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        found |= _first_argument_names(source, called)
        if called is not _REGISTRARS:
            found |= _wired_through_keywords(source)
            found |= _batched_names(source)
    return found


@pytest.mark.regression
def test_every_registered_job_type_is_enqueued_by_something() -> None:
    root = _source_root()
    registered = _across_the_tree(root, _REGISTRARS)
    enqueued = _across_the_tree(root, _ENQUEUERS)

    dead = sorted(name for name in registered - enqueued if name not in NOT_ENQUEUED_BY_SIFT)

    assert not dead, (
        "\nThese job types have a handler and nothing in Sift ever puts one in the queue.\n\n"
        "The work is written, registered and tested, and has never run on any install, which\n"
        "looks exactly like a working feature from every angle except using it. Either enqueue it\n"
        "from wherever it belongs, or add it to NOT_ENQUEUED_BY_SIFT with the reason.\n\n  "
        + "\n  ".join(dead)
        + "\n"
    )


def test_the_excuses_are_all_still_registered_job_types() -> None:
    registered = _across_the_tree(_source_root(), _REGISTRARS)
    stale = sorted(set(NOT_ENQUEUED_BY_SIFT) - registered)
    assert not stale, f"no handler is registered for these any more: {stale}"


def test_the_check_reads_both_spellings_of_a_job_type_and_ignores_a_computed_one() -> None:
    source = textwrap.dedent("""
        queue.enqueue(FACE_SWEEP, {"offset": 0})
        await context.enqueue_child(faces.FACE_SCAN, {"asset_id": one})
        await queue.enqueue(f"face_{suffix}")
        await self._enqueue(MUSIC_LOOKUP, {"asset_id": one}, dedupe=True)
        await queue.enqueue_many(CREATOR_PICTURE, payloads)
        await context.enqueue_children(FILE_PASS, payloads, priority=1)
        await self._enqueued(NOT_A_JOB)
        register_handler(FACE_REGROUP, handler)
    """)
    assert _first_argument_names(source, _ENQUEUERS) == {
        "FACE_SWEEP",
        "FACE_SCAN",
        "MUSIC_LOOKUP",
        "CREATOR_PICTURE",
        "FILE_PASS",
    }
    assert _first_argument_names(source, _REGISTRARS) == {"FACE_REGROUP"}


def test_a_scheduled_task_enqueues_its_job_type_and_a_read_naming_one_does_not() -> None:
    wired = _wired_through_keywords(
        textwrap.dedent("""
            register_schedule(ScheduledTask(id="scan", job_type=LIBRARY_SCAN, every=None))
            register_schedule(jobs.ScheduledTask(id="prune", job_type=search.SEARCH_EVENTS_PRUNE))
            await queue.waiting(job_type=FACE_SWEEP)
        """)
    )
    assert wired == {"LIBRARY_SCAN", "SEARCH_EVENTS_PRUNE"}


def test_a_real_use_is_counted() -> None:
    enqueued = textwrap.dedent("""
        SCAN = "scan"
        register_handler(SCAN, handle)
    """)
    assert uses("SCAN", enqueued) == 1
    assert uses("SCAN", "verify(origin=Origin.SCAN)") == 0


def _module_name(path: Path) -> str:
    return ".".join(path.relative_to(_source_root().parent).with_suffix("").parts)


def _declared_job_types() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(_source_root().rglob("*.py")):
        if "tests" in path.parts:
            continue
        names = _first_argument_names(path.read_text(encoding="utf-8"), _REGISTRARS)
        if not names:
            continue
        module = importlib.import_module(_module_name(path))
        for name in sorted(names):
            value = getattr(module, name, None)
            if isinstance(value, str):
                found[value] = f"{_module_name(path)}.{name}"
    return found


@pytest.mark.regression
def test_every_declared_handler_is_actually_claimed_when_the_app_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()):
            claimed = set(registered_job_names())
    finally:
        get_settings.cache_clear()

    declared = _declared_job_types()
    unclaimed = sorted(
        f"{job_type}  (declared at {where})"
        for job_type, where in declared.items()
        if job_type not in claimed and job_type not in NOT_CLAIMED_AT_BOOT
    )

    assert not unclaimed, (
        "\nThese job types have a handler in the source and nothing claimed one when the\n"
        "application was built. Anything that enqueues one gets `UnknownJobType`, which is a\n"
        "feature that raises the first time somebody uses it, and looks perfect from every angle\n"
        "except that one.\n\n  " + "\n  ".join(unclaimed) + "\n"
    )


def test_the_boot_excuses_are_all_still_declared_job_types() -> None:
    declared = set(_declared_job_types())
    stale = sorted(set(NOT_CLAIMED_AT_BOOT) - declared)

    assert not stale, (
        "\nNOT_CLAIMED_AT_BOOT names job types that no longer have a handler at all:\n\n  "
        + "\n  ".join(stale)
        + "\n"
    )


@pytest.mark.regression
def test_a_pair_built_for_a_batch_enqueue_counts_and_one_never_handed_in_does_not() -> None:
    batched = textwrap.dedent("""
        children = []
        children.append((FINGERPRINT_FILE, {"asset_id": asset_id}))
        children.extend([(jobs.THUMBNAIL, {})])
        await context.queue.enqueue_children(context.job.id, children)
    """)
    assert _batched_names(batched) == {"FINGERPRINT_FILE", "THUMBNAIL"}
    unhanded = textwrap.dedent("""
        children = [(FINGERPRINT_FILE, {"asset_id": asset_id})]
        return children
    """)
    assert _batched_names(unhanded) == set()
