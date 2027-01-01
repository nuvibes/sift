# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "check_comments.py"
_SPEC = importlib.util.spec_from_file_location("_comments", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
comments = importlib.util.module_from_spec(_SPEC)
sys.modules["_comments"] = comments
_SPEC.loader.exec_module(comments)

TOLD = frozenset({"What is answered."})


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("x = 1  # one\n", id="behind code"),
        pytest.param("# Why.\nx = 1\n", id="on its own line"),
        pytest.param('"""The module."""\nx = 1\n', id="a module's docstring"),
        pytest.param('def run():\n    """What."""\n    return 1\n', id="a function's"),
        pytest.param('class A:\n    """What."""\n', id="a class's"),
        pytest.param('class A:\n    b: int = 1\n    """What b is."""\n', id="a field's"),
        pytest.param("import a  # noqa: F401 (it registers)\n", id="prose behind a marker"),
        pytest.param("# quirk: " + "Windows waits " * 10 + "\n", id="a quirk over its length"),
        pytest.param("# quirk: Sift waits for Windows\n", id="a quirk about Sift"),
        pytest.param("# quirk:Windows waits\n", id="a quirk misspelled"),
    ],
)
def test_a_comment_is_refused(text: str) -> None:
    assert len(comments.python_faults(text, TOLD)) == 1


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("# SPDX-License-Identifier: AGPL-3.0-or-later\n", id="the license"),
        pytest.param("#!/usr/bin/env python3\nx = 1\n", id="the interpreter"),
        pytest.param("import a  # noqa: F401, E402\n", id="a lint marker"),
        pytest.param("x = f()  # type: ignore[arg-type]  # nosemgrep: a-rule\n", id="two markers"),
        pytest.param('# /// script\n# dependencies = ["a"]\n# ///\n', id="a script's own packages"),
        pytest.param("# quirk: Windows refuses to rename an open file\nx = 1\n", id="a quirk"),
        pytest.param('@router.get("/a")\ndef a():\n    """Every a."""\n', id="a route's docstring"),
        pytest.param('class A(Wire):\n    """What is answered."""\n', id="a published model's"),
        pytest.param('"""Usage."""\nprint(__doc__)\n', id="a docstring its module prints"),
        pytest.param('x = "# not one"\n', id="a string"),
    ],
)
def test_what_something_reads_is_kept(text: str) -> None:
    assert comments.python_faults(text, TOLD) == []


def test_a_script_and_a_workflow_are_read_but_for_their_here_documents() -> None:
    script = "#!/bin/sh\n# why\ncat <<'END'\n# text\nEND\n  # quirk: bash forgets\necho a # b\n"
    assert [line for line, _ in comments.hash_faults(script)] == [2]


def test_the_walk_reads_the_tree() -> None:
    read = comments.tracked()
    assert len(read) > comments.AT_LEAST
    assert {"scripts/check_comments.py", ".github/workflows/quick.yml"} <= set(read)
    assert not any(one.startswith("semgrep/") for one in read)
