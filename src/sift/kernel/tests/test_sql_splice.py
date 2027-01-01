# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.sql_splice import splice


def test_a_statement_and_its_fragments_have_to_name_each_other() -> None:
    assert splice("SELECT {{A}}", A="1") == "SELECT 1"
    with pytest.raises(RuntimeError, match=r"never names \{\{B\}\}"):
        splice("SELECT {{A}}", A="1", B="2")
    with pytest.raises(RuntimeError, match=r"still names \{\{B\}\}"):
        splice("SELECT {{A}} {{B}}", A="1")


def test_a_marker_written_inside_a_comment_is_refused_before_it_can_be_spliced() -> None:
    with pytest.raises(RuntimeError, match="written inside a comment"):
        splice("SELECT 1 -- the {{A}} rule lives here\nAND {{A}}", A="1")

    assert splice("SELECT {{A}} -- the rule", A="1") == "SELECT 1 -- the rule"
