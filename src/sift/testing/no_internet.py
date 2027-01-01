# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import NoReturn

import pytest

from sift.slices.download.sources.net import GuardedResolver


async def _resolve(_self: GuardedResolver, host: str, *_: object, **__: object) -> NoReturn:
    raise OSError(f"could not resolve {host!r}")


def no_internet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(GuardedResolver, "resolve", _resolve)
