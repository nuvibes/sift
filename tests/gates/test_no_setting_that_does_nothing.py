# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import inspect
import re
import sys
import textwrap
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from sift.kernel.settings_registry import ReadBy, registered_settings
from sift.kernel.wire import Wire
from sift.main import create_app
from tests.gates import client_source

pytestmark = [pytest.mark.gate]

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "src" / "sift"
CLIENT = REPO / "frontend" / "src"

CHANGES_NOTHING_ON_PURPOSE: dict[str, str] = {}


_MISSING = object()

_WRAPPERS = frozenset({"frozenset", "tuple", "set", "list", "dict", "MappingProxyType"})

Namespace = Mapping[str, object]


def _resolve(node: ast.expr, namespace: Namespace) -> object:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return namespace.get(node.id, _MISSING)
    if isinstance(node, ast.Attribute):
        base = _resolve(node.value, namespace)
        if isinstance(base, ModuleType):
            return vars(base).get(node.attr, _MISSING)
        if isinstance(base, type):
            return inspect.getattr_static(base, node.attr, _MISSING)
    return _MISSING


def _strings(value: object) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, Mapping):
        return {one for one in (*value.keys(), *value.values()) if isinstance(one, str)}
    if isinstance(value, tuple | list | set | frozenset):
        return {one for one in value if isinstance(one, str)}
    return set()


def _is_declaration(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant | ast.Name | ast.Attribute):
        return True
    if isinstance(node, ast.Dict | ast.Tuple | ast.List | ast.Set):
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _WRAPPERS
        and all(_is_declaration(one) for one in node.args)
    )


def _declared_values(tree: ast.Module) -> Iterator[tuple[ast.Assign | ast.AnnAssign, ast.expr]]:
    bodies: list[list[ast.stmt]] = [tree.body]
    while bodies:
        for statement in bodies.pop():
            if isinstance(statement, ast.ClassDef):
                bodies.append(statement.body)
            elif (
                isinstance(statement, ast.Assign | ast.AnnAssign)
                and statement.value is not None
                and _is_declaration(statement.value)
            ):
                yield statement, statement.value


def _is_registration(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id == "register_setting")
        or (isinstance(node.func, ast.Attribute) and node.func.attr == "register_setting")
    )


def _within(roots: Iterable[ast.AST]) -> set[int]:
    return {id(inner) for root in roots for inner in ast.walk(root)}


def declared_containers(tree: ast.Module, namespace: Namespace) -> dict[int, set[str]]:
    found: dict[int, set[str]] = {}
    for statement, value in _declared_values(tree):
        if not isinstance(value, ast.Dict | ast.Tuple | ast.List | ast.Set | ast.Call):
            continue
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
        named: set[str] = set()
        for inner in ast.walk(value):
            if isinstance(inner, ast.Constant | ast.Name | ast.Attribute):
                named |= _strings(_resolve(inner, namespace))
        for target in targets:
            if isinstance(target, ast.Name) and (live := namespace.get(target.id)) is not None:
                found[id(live)] = named
    return found


def reads(
    source: str,
    namespace: Namespace,
    *,
    wanted: set[str],
    makers: Iterable[object] = (),
    containers: Mapping[int, set[str]] | None = None,
) -> tuple[set[str], set[int]]:
    tree = ast.parse(source)
    read: set[str] = set()
    called: set[int] = set()
    for _node, keys, maker in _read_sites(tree, namespace, wanted, makers, containers):
        read |= keys
        if maker is not None:
            called.add(maker)
    return read, called


def _read_sites(
    tree: ast.Module,
    namespace: Namespace,
    wanted: set[str],
    makers: Iterable[object] = (),
    containers: Mapping[int, set[str]] | None = None,
) -> Iterator[tuple[ast.AST, set[str], int | None]]:
    skipped = _within(node for node in ast.walk(tree) if _is_registration(node))
    skipped |= _within(value for _statement, value in _declared_values(tree))
    if containers is None:
        containers = declared_containers(tree, namespace)
    maker_ids = {id(one) for one in makers}

    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Call) and id(target := _resolve(node.func, namespace)) in maker_ids:
            yield node, set(), id(target)
        if not isinstance(node, ast.Constant | ast.Name | ast.Attribute):
            continue
        if isinstance(node, ast.Name | ast.Attribute) and not isinstance(node.ctx, ast.Load):
            continue
        value = _resolve(node, namespace)
        keys = containers.get(id(value), set()) & wanted
        if isinstance(value, str) and value in wanted:
            keys = keys | {value}
        if keys:
            yield node, keys, None


_HOPS = 4


def _wire_fields(value: object) -> frozenset[str]:
    if isinstance(value, type) and issubclass(value, Wire):
        return frozenset(value.model_fields)
    return frozenset()


def _enclosing_function(
    node: ast.AST, parents: Mapping[int, ast.AST]
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    above = parents.get(id(node))
    while above is not None:
        if isinstance(above, ast.FunctionDef | ast.AsyncFunctionDef):
            return above
        above = parents.get(id(above))
    return None


def landing(
    node: ast.AST,
    tree: ast.Module,
    namespace: Namespace,
    parents: Mapping[int, ast.AST] | None = None,
    hops: int = 0,
) -> frozenset[str] | None:
    if hops > _HOPS:
        return None
    if parents is None:
        parents = {
            id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)
        }
    current: ast.AST = node
    while (above := parents.get(id(current))) is not None:
        if isinstance(above, ast.Lambda):
            return None
        if isinstance(above, ast.keyword) and above.arg is not None:
            call = parents.get(id(above))
            if not isinstance(call, ast.Call):
                return None
            return _through_keyword(call, above.arg, tree, namespace, parents, hops)
        if isinstance(above, ast.stmt):
            break
        current = above
    helper = _enclosing_function(node, parents)
    if helper is None or not helper.name.startswith("_") or helper not in tree.body:
        return None
    calls = [
        one
        for one in ast.walk(tree)
        if isinstance(one, ast.Call)
        and isinstance(one.func, ast.Name)
        and one.func.id == helper.name
    ]
    if not calls:
        return None
    found: set[str] = set()
    for call in calls:
        lands = landing(call, tree, namespace, parents, hops + 1)
        if lands is None:
            return None
        found |= lands
    return frozenset(found)


def _through_keyword(
    call: ast.Call,
    name: str,
    tree: ast.Module,
    namespace: Namespace,
    parents: Mapping[int, ast.AST],
    hops: int,
) -> frozenset[str] | None:
    fields = _wire_fields(_resolve(call.func, namespace))
    if name in fields:
        return frozenset({name})
    if fields:
        return None
    if not isinstance(call.func, ast.Name):
        return None
    builder = next(
        (
            one
            for one in tree.body
            if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef) and one.name == call.func.id
        ),
        None,
    )
    if builder is None:
        return None
    arguments = builder.args
    if name not in {one.arg for one in (*arguments.args, *arguments.kwonlyargs)}:
        return None
    found: set[str] = set()
    for use in ast.walk(builder):
        if isinstance(use, ast.Name) and use.id == name and isinstance(use.ctx, ast.Load):
            lands = landing(use, tree, namespace, parents, hops + 1)
            if lands is None:
                return None
            found |= lands
    return frozenset(found)


def client_reads_field(field: str, client: str) -> bool:
    escaped = re.escape(field)
    return re.search(rf"(?<=[\w)\]])\??\.{escaped}\b|\[['\"]{escaped}['\"]\]", client) is not None


def maker_pattern(function: object) -> re.Pattern[str] | None:
    try:
        found = ast.parse(textwrap.dedent(inspect.getsource(function)))  # type: ignore[arg-type]
    except (OSError, TypeError, SyntaxError):
        return None
    shapes: list[str] = []
    for node in ast.walk(found):
        if not isinstance(node, ast.Return):
            continue
        value = node.value
        if not isinstance(value, ast.JoinedStr) or not value.values:
            return None
        head = value.values[0]
        if not (isinstance(head, ast.Constant) and isinstance(head.value, str) and head.value):
            return None
        shapes.append(
            "".join(
                re.escape(part.value) if isinstance(part, ast.Constant) else ".+"
                for part in value.values
            )
        )
    return re.compile("|".join(f"(?:{one})" for one in shapes)) if shapes else None


def _loop_items(
    call: ast.Call, name: str, parents: Mapping[int, ast.AST], namespace: Namespace
) -> object:
    loop = parents.get(id(call))
    while loop is not None:
        if (
            isinstance(loop, ast.For)
            and isinstance(loop.target, ast.Name)
            and loop.target.id == name
        ):
            return _resolve(loop.iter, namespace)
        loop = parents.get(id(loop))
    return _MISSING


def located(source: str, namespace: Namespace) -> tuple[set[str], list[object]]:
    tree = ast.parse(source)
    parents = {
        id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)
    }
    keys: set[str] = set()
    makers: list[object] = []
    for call in (node for node in ast.walk(tree) if _is_registration(node)):
        assert isinstance(call, ast.Call)
        expression = next((one.value for one in call.keywords if one.arg == "key"), None)
        if expression is None:
            continue
        if isinstance(expression, ast.Call):
            if callable(maker := _resolve(expression.func, namespace)):
                makers.append(maker)
        elif isinstance(expression, ast.Subscript):
            keys |= _strings(_resolve(expression.value, namespace))
        elif isinstance(expression, ast.Attribute) and isinstance(expression.value, ast.Name):
            items = _loop_items(call, expression.value.id, parents, namespace)
            if isinstance(items, Iterable) and not isinstance(items, str):
                keys |= {
                    one
                    for item in items
                    if isinstance(one := getattr(item, expression.attr, None), str)
                }
            elif isinstance(value := _resolve(expression, namespace), str):
                keys.add(value)
        elif isinstance(value := _resolve(expression, namespace), str):
            keys.add(value)
    return keys, makers


def _server_modules() -> list[tuple[str, Namespace]]:
    found: list[tuple[str, Namespace]] = []
    for path in sorted(SERVER.rglob("*.py")):
        if "tests" in path.parts:
            continue
        parts = path.relative_to(SERVER.parent).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        module = sys.modules.get(name)
        found.append((path.read_text(encoding="utf-8"), vars(module) if module else {}))
    return found


def _client_text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8") for path in client_source(CLIENT, ".ts", ".svelte")
    )


def unread_settings(
    registered: Mapping[str, ReadBy],
    modules: Iterable[tuple[str, Namespace]],
    client: str,
) -> tuple[list[str], list[str]]:
    every = list(modules)
    wanted = set(registered)
    keys: set[str] = set()
    makers: list[object] = []
    containers: dict[int, set[str]] = {}
    for source, namespace in every:
        found, built_by = located(source, namespace)
        keys |= found
        makers += built_by
        containers.update(declared_containers(ast.parse(source), namespace))

    patterns = [(maker, maker_pattern(maker)) for maker in makers]
    made_by: dict[str, int] = {}
    for key in wanted - keys:
        for maker, pattern in patterns:
            if pattern is not None and pattern.fullmatch(key):
                made_by[key] = id(maker)
    unfound = sorted(wanted - keys - set(made_by))

    read: set[str] = set()
    called: set[int] = set()
    reported: dict[str, set[str]] = {}
    for source, namespace in every:
        tree = ast.parse(source)
        parents = {
            id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)
        }
        for node, keys, maker in _read_sites(tree, namespace, wanted, makers, containers):
            if maker is not None:
                called.add(maker)
                continue
            lands = landing(node, tree, namespace, parents)
            if lands is None:
                read |= keys
            else:
                for key in keys:
                    reported.setdefault(key, set()).update(lands)

    def is_read(key: str, side: ReadBy) -> bool:
        if side is not ReadBy.SERVER:
            return key in client
        if key in read or made_by.get(key) in called:
            return True
        return any(client_reads_field(field, client) for field in reported.get(key, ()))

    unread = sorted(
        key for key, side in registered.items() if key not in unfound and not is_read(key, side)
    )
    return unread, unfound


@pytest.mark.regression
def test_every_setting_is_read_by_something() -> None:
    create_app()
    registered = {key: one.read_by for key, one in registered_settings().items()}

    unread, unfound = unread_settings(registered, _server_modules(), _client_text())
    inert = [key for key in unread if key not in CHANGES_NOTHING_ON_PURPOSE]

    assert not unfound, (
        "\nThis gate cannot find how these settings are registered, so it cannot say whether\n"
        "anything reads them. Register the key through a constant, a literal, an entry of a\n"
        "declared map, a field of a declared list, or a function returning an f-string with a\n"
        "fixed head, or teach `located` the new shape.\n\n  " + "\n  ".join(unfound) + "\n"
    )
    assert not inert, (
        "\nThese settings are declared, drawn on a screen and read by nothing.\n\n"
        "Pressing one stores a value and changes no behaviour anywhere, which looks exactly\n"
        "like a working control, because the control IS working. Either read it where it is\n"
        "meant to take effect, mark it read_by=ReadBy.CLIENT if the browser is what acts on it,\n"
        "or add it to CHANGES_NOTHING_ON_PURPOSE with the reason.\n\n  " + "\n  ".join(inert) + "\n"
    )


def test_every_registered_setting_is_asked_about() -> None:
    create_app()
    registered = {key: one.read_by for key, one in registered_settings().items()}
    _unread, unfound = unread_settings(registered, _server_modules(), _client_text())
    assert len(registered) >= 167, f"only {len(registered)} settings registered"
    assert unfound == []


def test_a_setting_the_browser_only_draws_is_not_counted_as_read() -> None:
    create_app()
    registered = registered_settings()
    server_side = [key for key, one in registered.items() if one.read_by is ReadBy.SERVER]

    assert server_side, "no setting says the server acts on it, so the server half checks nothing"
    assert all(one.read_by in (ReadBy.SERVER, ReadBy.CLIENT) for one in registered.values())
    declared = 'LOUD_KEY = "playback.loud"\nregister_setting(key=LOUD_KEY)\n'
    unread, _ = unread_settings(
        {"playback.loud": ReadBy.SERVER},
        [(declared, {"LOUD_KEY": "playback.loud"})],
        client="const drawn = 'playback.loud';",
    )
    assert unread == ["playback.loud"]


def test_the_excuses_are_all_still_registered_settings() -> None:
    create_app()
    stale = sorted(set(CHANGES_NOTHING_ON_PURPOSE) - set(registered_settings()))
    assert not stale, f"these are not settings any more: {stale}"


def test_declaring_a_setting_is_not_counted_as_reading_it() -> None:
    only_declared = textwrap.dedent("""
        LOUD_KEY = "playback.loud"
        WATCHED = (LOUD_KEY,)
        class Keys:
            LOUD = "playback.loud"
        register_setting(key=LOUD_KEY, scope="user", default=False)
    """)
    namespace = {"LOUD_KEY": "playback.loud", "WATCHED": ("playback.loud",)}
    assert reads(only_declared, namespace, wanted={"playback.loud"}) == (set(), set())
    assert located(only_declared, namespace) == ({"playback.loud"}, [])


def test_the_ways_a_setting_is_actually_read_all_count() -> None:
    namespace: dict[str, object] = {"LOUD_KEY": "playback.loud"}
    passed_to_a_reader = "async def f():\n    await settings.get_app(LOUD_KEY)"
    mapped_from_a_job_type = "def f():\n    keys = {media_jobs.THUMBNAIL: LOUD_KEY}"
    looked_up = "def f(values):\n    return values[LOUD_KEY]"
    the_literal = "async def f():\n    await settings.get_app('playback.loud')"
    through_a_module = "async def f():\n    await settings.get_app(player.LOUD_KEY)"
    player = ModuleType("player")
    player.LOUD_KEY = "playback.loud"  # type: ignore[attr-defined]

    for source in (passed_to_a_reader, mapped_from_a_job_type, looked_up, the_literal):
        assert reads(source, namespace, wanted={"playback.loud"})[0] == {"playback.loud"}, source
    found, _ = reads(through_a_module, {"player": player}, wanted={"playback.loud"})
    assert found == {"playback.loud"}


def test_a_declared_list_is_read_when_it_is_used() -> None:
    declared = "WATCHED = (LOUD_KEY, QUIET_KEY)\n"
    used = declared + "def react(key):\n    return key in WATCHED\n"
    namespace = {
        "LOUD_KEY": "playback.loud",
        "QUIET_KEY": "playback.quiet",
        "WATCHED": ("playback.loud", "playback.quiet"),
    }
    wanted = {"playback.loud", "playback.quiet"}
    assert reads(used, namespace, wanted=wanted)[0] == wanted
    assert reads(declared, namespace, wanted=wanted)[0] == set()


def test_a_map_declared_in_one_module_is_read_in_another() -> None:
    targets = {"small": "compress.small"}
    declaring = 'KEY_FOR_PRESET = {"small": SMALL_KEY}\nregister_setting(key=SMALL_KEY)\n'
    looking_up = "async def f(preset):\n    await read(KEY_FOR_PRESET[preset])\n"
    unread, _ = unread_settings(
        {"compress.small": ReadBy.SERVER},
        [
            (declaring, {"SMALL_KEY": "compress.small", "KEY_FOR_PRESET": targets}),
            (looking_up, {"KEY_FOR_PRESET": targets}),
        ],
        client="",
    )
    assert unread == []


def test_a_registry_filled_at_run_time_does_not_vouch_for_every_setting() -> None:
    source = "_REGISTRY = {}\ndef get(key):\n    return _REGISTRY[key]\n"
    namespace = {"_REGISTRY": {"playback.loud": object()}}
    assert reads(source, namespace, wanted={"playback.loud"})[0] == set()


def test_two_constants_with_one_name_are_two_settings() -> None:
    reader = "async def f():\n    await settings.get_app(ENABLED_KEY)"
    declarer = 'ENABLED_KEY = "{}"\nregister_setting(key=ENABLED_KEY)\n'
    unread, unfound = unread_settings(
        {"semantic.enabled": ReadBy.SERVER, "watermarks.enabled": ReadBy.SERVER},
        [
            (reader, {"ENABLED_KEY": "semantic.enabled"}),
            (declarer.format("semantic.enabled"), {"ENABLED_KEY": "semantic.enabled"}),
            (declarer.format("watermarks.enabled"), {"ENABLED_KEY": "watermarks.enabled"}),
        ],
        client="",
    )
    assert (unread, unfound) == (["watermarks.enabled"], [])


def _strategy(subject: str, key: str) -> str:
    return f"enrich.{subject}.{key}"


def _invent(subject: str) -> str:
    return f"stash_boxes.invent.{subject}"


def test_a_setting_built_by_a_function_is_read_when_the_function_is_called() -> None:
    registering = textwrap.dedent("""
        for subject in SUBJECTS:
            register_setting(key=_strategy(subject, "birthdate"))
            register_setting(key=_invent(subject))
    """)
    reading = "async def f(subject):\n    await settings.get_app(_strategy(subject, 'birthdate'))"
    namespace = {"_strategy": _strategy, "_invent": _invent, "SUBJECTS": ("person",)}
    registered = {
        "enrich.person.birthdate": ReadBy.SERVER,
        "stash_boxes.invent.person": ReadBy.SERVER,
    }
    unread, unfound = unread_settings(
        registered, [(registering, namespace), (reading, namespace)], client=""
    )
    assert (unread, unfound) == (["stash_boxes.invent.person"], [])


def test_a_function_whose_key_starts_with_a_hole_is_not_a_pattern() -> None:

    def anything(value: str) -> str:
        return f"{value}"

    assert maker_pattern(_strategy) is not None
    assert maker_pattern(anything) is None


def test_a_field_of_each_item_a_loop_walks_is_located() -> None:
    source = "for _mark in MARKS:\n    register_setting(key=_mark.key)\n"
    marks = (SimpleNamespace(key="browse.one"), SimpleNamespace(key="browse.two"))
    namespace = {"MARKS": marks, "_mark": marks[-1]}
    assert located(source, namespace) == ({"browse.one", "browse.two"}, [])


def test_a_registration_in_a_shape_nobody_taught_it_is_named_not_skipped() -> None:
    source = "register_setting(key=compute()[0])\n"
    unread, unfound = unread_settings(
        {"mystery.key": ReadBy.SERVER}, [(source, {"compute": lambda: "mystery.key"})], client=""
    )
    assert unfound == ["mystery.key"]
    assert unread == []


class _Answer(Wire):
    offer: bool = False


_REPORTED_ONLY = textwrap.dedent("""
    register_setting(key=OFFER_KEY)

    async def _should_offer(hub):
        answered = str(await hub.get_app(OFFER_KEY))
        return answered != "done"

    def _view(*, offer):
        return _Answer(offer=offer)

    async def result(hub):
        return _view(offer=await _should_offer(hub))
""")


def test_a_setting_only_reported_to_a_screen_that_never_reads_it_is_not_read() -> None:
    namespace = {"OFFER_KEY": "performance.offer", "_Answer": _Answer}
    registered = {"performance.offer": ReadBy.SERVER}

    unread, _ = unread_settings(registered, [(_REPORTED_ONLY, namespace)], client="const a = 1;")
    assert unread == ["performance.offer"]

    styled, _ = unread_settings(registered, [(_REPORTED_ONLY, namespace)], client=".offer { }")
    assert styled == ["performance.offer"]


def test_the_same_setting_counts_once_a_screen_reads_the_field() -> None:
    namespace = {"OFFER_KEY": "performance.offer", "_Answer": _Answer}
    unread, unfound = unread_settings(
        {"performance.offer": ReadBy.SERVER},
        [(_REPORTED_ONLY, namespace)],
        client="{#if selfTest.offer}<Offer />{/if}",
    )
    assert (unread, unfound) == ([], [])


def test_a_read_that_decides_what_the_server_does_is_still_a_read() -> None:
    source = textwrap.dedent("""
        register_setting(key=OFFER_KEY)

        async def _limit(hub):
            return await hub.get_app(OFFER_KEY)

        async def run(hub):
            if await _limit(hub):
                start_the_work()
    """)
    unread, unfound = unread_settings(
        {"performance.offer": ReadBy.SERVER},
        [(source, {"OFFER_KEY": "performance.offer"})],
        client="",
    )
    assert (unread, unfound) == ([], [])


NOT_ON_A_SCREEN_ON_PURPOSE: dict[str, str] = {
    "backup.keep": "drawn by the Backup pane through its own endpoint",
    "backup.folder": "drawn by the Backup pane through its own endpoint",
    "updates.dismissed_version": "state written by dismissing the banner, not a control",
    "faces.model": "kept off the pane on purpose: a licensing choice, not a preference",
}


def _generic_sections() -> set[str]:
    found: set[str] = set()
    for path in client_source(CLIENT, ".svelte", ".ts"):
        text = path.read_text(encoding="utf-8")
        if "section?.settings" not in text and "section.settings" not in text:
            continue
        for match in re.finditer(r"""SECTION\s*=\s*['"]([^'"]+)['"]""", text):
            found.add(match.group(1))
    return found


@pytest.mark.regression
def test_every_setting_is_on_a_screen_somebody_can_reach() -> None:
    create_app()
    registered = registered_settings()
    client = _client_text()
    generic = _generic_sections()

    unreachable: list[str] = []
    for key, setting in sorted(registered.items()):
        if key in NOT_ON_A_SCREEN_ON_PURPOSE:
            continue
        section = getattr(setting, "section", None)
        if section in generic:
            continue
        if key in client:
            continue
        unreachable.append(f"{key} (declared into section {section!r}, which nothing renders)")

    assert not unreachable, (
        "\nThese settings are declared and read, and appear on no screen.\n\n"
        "The server acts on the value, so the gate above is satisfied and nothing complains,\n"
        "but the only way to change one is to edit the database by hand, which means the default\n"
        "is the whole of the decision. Either render the section generically (see Performance),\n"
        "name the key in the pane that should show it, or say why in NOT_ON_A_SCREEN_ON_PURPOSE.\n\n  "
        + "\n  ".join(unreachable)
        + "\n"
    )


def test_the_screen_excuses_are_all_still_registered_settings() -> None:
    create_app()
    stale = sorted(set(NOT_ON_A_SCREEN_ON_PURPOSE) - set(registered_settings()))
    assert not stale, f"these are not settings any more: {stale}"


def test_a_pane_that_picks_one_key_is_not_counted_as_rendering_its_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "Renders.svelte").write_text(
        "const SECTION = 'Everything';\nentries = section?.settings ?? [];\n"
    )
    (tmp_path / "PicksOne.svelte").write_text(
        "const SECTION = 'JustTheOne';\n"
        "const entry = sections.flatMap((s) => s.settings ?? []).find((o) => o.key === SOME_KEY);\n"
    )
    monkeypatch.setattr(
        "tests.gates.test_no_setting_that_does_nothing.CLIENT", tmp_path, raising=False
    )
    import tests.gates.test_no_setting_that_does_nothing as module

    monkeypatch.setattr(module, "CLIENT", tmp_path)
    assert module._generic_sections() == {"Everything"}
