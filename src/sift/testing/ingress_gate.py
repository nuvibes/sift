# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from sift.kernel.ingress import ALLOWED_EXTENSIONS

_TAKES_A_FILE_IN = frozenset(
    {
        "ingest",
        "hash_file",
        "identity_file",
        "content_hash",
        "index_asset",
        "upsert_asset",
        "add_location",
    }
)


def unguarded_ingress(source_root: Path) -> Iterator[str]:
    for module in sorted(source_root.rglob("*.py")):
        if "tests" in module.parts:
            continue

        text = module.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(module))
        where = module.relative_to(source_root.parent)

        imports_gate = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "sift.kernel.ingress"
            and any(alias.name == "verify_ingress" for alias in node.names)
            for node in ast.walk(tree)
        )

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _called_name(node)

            if name == "IngressResult":
                yield f"{where}: constructs IngressResult; only the ingress gate may mint one"
            elif name in _TAKES_A_FILE_IN and not imports_gate:
                yield f"{where}: calls {name}() without importing verify_ingress"

        for extensions in _extension_literals(tree):
            if len(extensions & ALLOWED_EXTENSIONS) >= 3:
                yield f"{where}: has its own media extension list; import ALLOWED_MEDIA instead"


def _called_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _extension_literals(tree: ast.AST) -> Iterator[set[str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Set | ast.List | ast.Tuple):
            elements: list[ast.expr] = list(node.elts)
        elif isinstance(node, ast.Dict):
            elements = [key for key in node.keys if key is not None]
        else:
            continue

        values = {
            element.value.lower()
            for element in elements
            if isinstance(element, ast.Constant) and isinstance(element.value, str)
        }
        if values:
            yield values
