# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from sift.slices.browse.wall_question import NAMED
from sift.slices.loops.router import OWN as LOOPS_OWN
from sift.slices.search.filter_parse import BESIDE_FILTERS, FILTER_NAMES
from sift.slices.search.filters import ALIASES, Field

pytestmark = [pytest.mark.gate, pytest.mark.unit]

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "sift"
SCHEMA = ROOT / "frontend" / "openapi.json"

_VERBS = {"get", "post", "put", "patch", "delete", "head", "options"}

_QUERY_LANGUAGE = {
    "/api/assets",
    "/api/assets/facets",
    "/api/assets/facets/columns",
    "/api/assets/random",
    "/api/loops",
    "/api/collections/{collection_id}/items",
}

_KEEPS_A_SELECTION = ("POST", "/api/selections")


def _recognised_filters() -> set[str]:
    return {"q"} | {field.value for field in Field} | set(ALIASES)


def declared_parameters(schema: dict[str, object]) -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    paths = schema["paths"]
    assert isinstance(paths, dict)
    for template, operations in paths.items():
        for method, operation in operations.items():
            if method.lower() not in _VERBS:
                continue
            parameters = operation.get("parameters", []) if isinstance(operation, dict) else []
            found[(method.upper(), template)] = {
                one["name"] for one in parameters if one.get("in") == "query"
            }
    return found


def template_of(literal: str, templates: list[str]) -> str | None:
    literal = literal.split("?", 1)[0].rstrip("/") or "/"
    for template in sorted(templates, key=lambda one: (one.count("{"), -len(one))):
        pattern = (
            "^"
            + re.sub(
                r"\{[^}]+\}", "[^/]+", re.escape(template).replace("\\{", "{").replace("\\}", "}")
            )
            + "$"
        )
        pattern = re.sub(r"\{[^}]+\}", "[^/]+", pattern)
        if re.match(pattern, literal):
            return template
    return None


def _keys_sent(node: ast.Call, literal: str) -> set[str]:
    keys: set[str] = set()
    for keyword in node.keywords:
        if keyword.arg == "params" and isinstance(keyword.value, ast.Dict):
            for key in keyword.value.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    keys.add(key.value)
    if "?" in literal:
        for pair in literal.split("?", 1)[1].split("&"):
            if "=" in pair:
                keys.add(pair.split("=", 1)[0])
    return keys


def requests_in(text: str) -> list[tuple[int, str, str, set[str]]]:
    found: list[tuple[int, str, str, set[str]]] = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        attribute = node.func.attr
        if attribute == "request":
            if len(node.args) < 2 or not isinstance(node.args[0], ast.Constant):
                continue
            verb, address = str(node.args[0].value).upper(), node.args[1]
        elif attribute in _VERBS:
            verb, address = attribute.upper(), node.args[0] if node.args else None
        else:
            continue
        if not isinstance(address, ast.Constant) or not isinstance(address.value, str):
            continue
        if not address.value.startswith("/"):
            continue
        keys = _keys_sent(node, address.value)
        if keys:
            found.append((node.lineno, verb, address.value, keys))
    return found


def discarded_in(text: str, schema: dict[str, object]) -> list[tuple[int, str, str, list[str]]]:
    declared = declared_parameters(schema)
    paths = schema["paths"]
    assert isinstance(paths, dict)
    templates = list(paths)
    found: list[tuple[int, str, str, list[str]]] = []
    for line, verb, literal, keys in requests_in(text):
        template = template_of(literal, templates)
        allowed = declared.get((verb, template)) if template else None
        if template is None or allowed is None:
            continue
        if template in _QUERY_LANGUAGE or (verb, template) == _KEEPS_A_SELECTION:
            allowed = allowed | _recognised_filters()
        unknown = sorted(keys - allowed)
        if unknown:
            found.append((line, verb, template, unknown))
    return found


def test_every_query_parameter_a_test_sends_is_one_its_route_reads() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))

    discarded: list[str] = []
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" not in path.parts:
            continue
        for line, verb, template, unknown in discarded_in(path.read_text(encoding="utf-8"), schema):
            where = path.relative_to(ROOT)
            discarded.append(f"{where}:{line} sends {unknown} to {verb} {template}")

    assert not discarded, (
        "\nThese send a query parameter the route does not declare. FastAPI discards it in\n"
        "silence, so the request is answered over the WHOLE population and the test passes\n"
        "having proved nothing about the filtering it names.\n\n  " + "\n  ".join(discarded) + "\n"
    )


def test_the_filter_engine_knows_every_parameter_of_the_reads_that_hand_it_their_address() -> None:
    declared = declared_parameters(json.loads(SCHEMA.read_text(encoding="utf-8")))
    own = {"/api/loops": LOOPS_OWN, "/api/selections": {NAMED}}
    reads = [("GET", one) for one in sorted(_QUERY_LANGUAGE)] + [_KEEPS_A_SELECTION]
    beside: set[str] = set()
    for read in reads:
        beside |= declared[read] - own.get(read[1], set()) - FILTER_NAMES

    assert beside == BESIDE_FILTERS


def test_a_parameter_no_route_declares_is_found() -> None:
    planted = 'client.get("/api/jobs", params={"job_type": "probe"})\n'

    (found,) = requests_in(planted)

    assert found[1:] == ("GET", "/api/jobs", {"job_type"})


def test_a_parameter_written_into_the_address_is_read_too() -> None:
    planted = 'client.get("/api/jobs?job_type=probe&limit=2")\n'

    (found,) = requests_in(planted)

    assert found[3] == {"job_type", "limit"}


def test_a_request_made_through_request_is_read() -> None:
    planted = 'client.request("DELETE", "/api/jobs", params={"type": "probe"})\n'

    (found,) = requests_in(planted)

    assert found[1:] == ("DELETE", "/api/jobs", {"type"})


def test_a_bar_filter_sent_to_a_collections_contents_is_read() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    planted = 'client.get("/api/collections/c1/items", params={"media": "video", "limit": 2})\n'

    assert discarded_in(planted, schema) == []
    assert discarded_in(planted.replace('"media"', '"medium"'), schema) == [
        (1, "GET", "/api/collections/{collection_id}/items", ["medium"])
    ]


def test_a_request_with_no_query_at_all_is_not_reported() -> None:
    assert requests_in('client.get("/api/jobs")\n') == []


def test_an_address_built_from_a_variable_is_left_alone() -> None:
    assert requests_in('client.get(f"/api/jobs/{job_id}", params={"type": "probe"})\n') == []


def test_a_literal_path_is_matched_to_the_route_it_belongs_to() -> None:
    templates = ["/api/assets", "/api/assets/random", "/api/assets/{asset_id}"]

    assert template_of("/api/assets", templates) == "/api/assets"
    assert template_of("/api/assets/random", templates) == "/api/assets/random"
    assert template_of("/api/assets/01HX", templates) == "/api/assets/{asset_id}"
    assert template_of("/api/nothing", templates) is None


def test_the_query_language_names_are_read_from_the_parser() -> None:
    recognised = _recognised_filters()

    assert "q" in recognised
    assert {field.value for field in Field} <= recognised
    assert set(ALIASES) <= recognised
