# SPDX-License-Identifier: AGPL-3.0-or-later
"""An app under test whose looks for a name all fail, as on a computer with no internet."""

from __future__ import annotations

from typing import NoReturn

import pytest

from sift.slices.download.sources.net import GuardedResolver


async def _resolve(_self: GuardedResolver, host: str, *_: object, **__: object) -> NoReturn:
    raise OSError(f"could not resolve {host!r}")


def no_internet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every address Sift would look up is one it cannot find, and none is asked for."""
    monkeypatch.setattr(GuardedResolver, "resolve", _resolve)
