# SPDX-License-Identifier: AGPL-3.0-or-later
"""A still and a hover clip are drawn where Sift's folder lets the account change files but not
label them: Modify without Full control, as a new folder on any drive gives."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import subprocess_confine as confine
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, DerivativeKind, Ingested
from sift.kernel.hardware import HardwareReport
from sift.slices.media_jobs import jobs
from sift.slices.media_jobs.tests.support import Context

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "win32", reason="integrity labels are Windows'"),
]


@pytest.fixture
def settings(tmp_path: Path, modify_only: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=modify_only / "cache")


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> confine._State:
    fresh = confine._State()
    monkeypatch.setattr(confine, "_STATE", fresh)
    return fresh


def _left_behind(settings: Settings) -> list[str]:
    return [one.name for one in settings.cache_dir.rglob(f"{confine.STAGE_PREFIX}*")]


@pytest.mark.parametrize(
    ("job", "kind"),
    [("thumbnail", DerivativeKind.THUMB), ("preview", DerivativeKind.PREVIEW)],
)
async def test_it_is_drawn_confined_and_moved_into_place(
    job: str,
    kind: DerivativeKind,
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    state: confine._State,
) -> None:
    await getattr(jobs, job)(
        await context_for(job, {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    drawn = await content_store.derivatives(ingested_video.asset.id)
    assert [one.kind for one in drawn] == [kind]
    kept = settings.cache_dir / drawn[0].rel_cache_path
    assert kept.stat().st_size > 0
    assert kept.stat().st_size == drawn[0].size_bytes
    # The folder refuses a label, so the tool wrote beside it: confined all the same.
    assert not confine.set_label(kept, confine.LOW_LABEL)
    assert state.lost == {}
    assert _left_behind(settings) == []
