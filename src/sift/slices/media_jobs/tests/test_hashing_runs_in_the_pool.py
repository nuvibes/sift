# SPDX-License-Identifier: AGPL-3.0-or-later
"""The fingerprints' arithmetic and the index walk run in the preparation pool, never in the
backend, where their pure Python would share the interpreter with every request being answered.

Each is asked of the pool as a step (`kernel.ml.steps`); the answers are the functions' own.
"""

from __future__ import annotations

import ast
import importlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from sift.kernel import lanes, mp4
from sift.kernel.content import perceptual
from sift.kernel.ml import steps
from sift.slices.media_jobs import fingerprints, probing

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3]

#: The pure-Python work, where it is defined, and the one module that may call it.
RUN_IN_THE_POOL = {
    ("perceptual", "phash"): (
        "sift/kernel/content/perceptual.py",
        "sift/slices/media_jobs/fingerprinting.py",
    ),
    ("perceptual", "video_phash"): (
        "sift/kernel/content/perceptual.py",
        "sift/slices/media_jobs/fingerprinting.py",
    ),
    ("mp4", "worst_gap"): ("sift/kernel/mp4.py", "sift/slices/media_jobs/interleave.py"),
}


def _calls(path: Path) -> set[tuple[str, str]]:
    """Each `module.function(...)` called, and each function imported by name from those two."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
        ):
            found.add((node.func.value.id, node.func.attr))
        if isinstance(node, ast.ImportFrom) and node.module in {
            "sift.kernel.content.perceptual",
            "sift.kernel.mp4",
        }:
            found |= {(node.module.rsplit(".", 1)[1], one.name) for one in node.names}
    return found


def test_the_pure_python_hashing_is_called_only_from_a_step_module() -> None:
    """A later edit that calls one of these in a job handler again puts it back in the backend."""
    offenders = []
    for path in sorted(SOURCE.rglob("*.py")):
        relative = path.relative_to(SOURCE.parent).as_posix()
        if "/tests/" in relative or relative.startswith("sift/testing/"):
            continue
        for call in sorted(_calls(path) & set(RUN_IN_THE_POOL)):
            if relative not in RUN_IN_THE_POOL[call]:
                offenders.append(f"{relative} calls {call[0]}.{call[1]}")
    assert offenders == []


@pytest.mark.parametrize(
    "step", [fingerprints.FRAME_HASHES, fingerprints.SCENE_HASH, probing.WORST_GAP]
)
def test_each_step_names_a_function_the_pool_can_import(step: steps.Step) -> None:
    """The backend holds only a step's name; a typo would fail every file in the pool."""
    assert callable(getattr(importlib.import_module(step.module), step.function))


class Asked:
    """The pool, standing in: records each ask and gives the answer it was handed."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.asked: list[tuple[str, Any, dict[str, Any]]] = []

    def run(self, step: steps.Step, picture: steps.Picture, params: Any, **_: Any) -> Any:
        self.asked.append((step.name, picture, dict(params)))
        answer = self.answers[step.name]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def here_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any of the moved work run in this process fails the test."""

    def refused(*_: Any, **__: Any) -> Any:
        raise AssertionError("the backend did the pool's work itself")

    monkeypatch.setattr(perceptual, "phash", refused)
    monkeypatch.setattr(perceptual, "video_phash", refused)
    monkeypatch.setattr(mp4, "worst_gap", refused)


def _frame(value: int) -> bytes:
    return bytes((value + index) % 256 for index in range(perceptual.HASH_FRAME_SIZE**2))


async def test_a_files_frames_are_one_ask_and_the_gaps_stay_gaps(
    here_refused: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = Asked({fingerprints.FRAME_HASHES.name: {"hashes": ["aa", "bb", "cc"]}})
    monkeypatch.setattr(steps, "POOL", pool)

    hashes = await fingerprints._hashes_of([_frame(1), None, _frame(2), b"", _frame(3)])

    assert hashes == ["aa", None, "bb", None, "cc"]
    ((name, picture, params),) = pool.asked
    assert name == fingerprints.FRAME_HASHES.name
    assert params == {"lengths": [perceptual.HASH_FRAME_SIZE**2] * 3}
    assert isinstance(picture, steps.PictureFrame)
    assert picture.array.tobytes() == _frame(1) + _frame(2) + _frame(3)


async def test_no_frame_at_all_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = Asked({})
    monkeypatch.setattr(steps, "POOL", pool)
    assert await fingerprints._hashes_of([None, b""]) == [None, None]
    assert pool.asked == []


async def test_a_refusal_the_step_raised_is_raised_here_as_its_own_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A frame of the wrong length is a ValueError, as it was; any other failure stays as it is."""
    refused = steps.StepFailed("ValueError", "a 32x32 frame is 1024 bytes")
    monkeypatch.setattr(steps, "POOL", Asked({fingerprints.FRAME_HASHES.name: refused}))
    with pytest.raises(ValueError, match="1024 bytes"):
        await fingerprints._hashes_of([b"\x00" * 10])
    other = steps.StepFailed("KeyError", "lengths")
    monkeypatch.setattr(steps, "POOL", Asked({fingerprints.FRAME_HASHES.name: other}))
    with pytest.raises(steps.StepFailed, match="lengths"):
        await fingerprints._hashes_of([b"\x00" * 10])


def test_the_steps_answer_exactly_what_the_functions_do(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    frames = [rng.integers(0, 256, perceptual.HASH_FRAME_SIZE**2, dtype=np.uint8) for _ in range(5)]
    answer = steps.run_here(
        fingerprints.FRAME_HASHES,
        steps.picture_frame(np.concatenate(frames)),
        {"lengths": [one.size for one in frames]},
    )
    assert answer["hashes"] == [perceptual.phash(one.tobytes()) for one in frames]

    with pytest.raises(steps.StepFailed, match="1024 bytes"):
        steps.run_here(
            fingerprints.FRAME_HASHES, steps.picture_frame(frames[0][:10]), {"lengths": [10]}
        )

    shots = []
    for index in range(25):
        shot = tmp_path / f"{index}.bmp"
        shot.write_bytes(_bmp(rng.integers(0, 256, (9, 16, 3), dtype=np.uint8)))
        shots.append(shot)
    answer = steps.run_here(fingerprints.SCENE_HASH, None, {"files": [str(one) for one in shots]})
    assert answer == {"hash": perceptual.video_phash([one.read_bytes() for one in shots])}

    absent = steps.run_here(fingerprints.SCENE_HASH, None, {"files": [str(tmp_path / "gone")]})
    assert "gone" in absent["unread"]
    empty = tmp_path / "empty.bmp"
    empty.write_bytes(b"")
    assert steps.run_here(fingerprints.SCENE_HASH, None, {"files": [str(empty)]}) == {"hash": None}
    assert steps.run_here(probing.WORST_GAP, None, {"path": str(tmp_path / "gone.mp4")}) == {
        "gap": mp4.worst_gap(tmp_path / "gone.mp4")
    }


def _bmp(pixels: np.ndarray) -> bytes:
    """A 24-bit bottom-up BMP of these pixels, the form the stash-box stills are written in."""
    height, width = int(pixels.shape[0]), int(pixels.shape[1])
    stride = (width * 3 + 3) // 4 * 4
    rows = b"".join(
        bytes(pixels[row, :, ::-1].tobytes()).ljust(stride, b"\x00")
        for row in range(height - 1, -1, -1)
    )
    header = (
        b"BM" + (54 + len(rows)).to_bytes(4, "little") + b"\x00" * 4 + (54).to_bytes(4, "little")
    )
    info = (
        (40).to_bytes(4, "little")
        + width.to_bytes(4, "little")
        + height.to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (24).to_bytes(2, "little")
        + b"\x00" * 24
    )
    return header + info + rows


async def test_a_still_that_cannot_be_read_is_raised_as_the_read_raised_it(
    here_refused: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stash-box stills are read in the pool; a failed read is an OSError here, as it was."""
    pool = Asked({fingerprints.SCENE_HASH.name: {"unread": "[Errno 2] gone.bmp"}})
    monkeypatch.setattr(steps, "POOL", pool)

    async def to_files(*_: Any, **__: Any) -> list[Path]:
        return [tmp_path / "gone.bmp"]

    monkeypatch.setattr(fingerprints, "moments_to_files", to_files)
    source: Any = SimpleNamespace(asset=SimpleNamespace(id="a"), path=tmp_path / "a.mp4")
    probed: Any = SimpleNamespace(duration_seconds=30.0)
    settings: Any = None

    with pytest.raises(OSError, match=r"gone\.bmp"):
        await fingerprints._video_phash(source, probed, settings=settings)
    ((name, picture, params),) = pool.asked
    assert (name, picture, params) == (
        fingerprints.SCENE_HASH.name,
        None,
        {"files": [str(tmp_path / "gone.bmp")]},
    )

    pool.answers[fingerprints.SCENE_HASH.name] = {"hash": "0123456789abcdef"}
    assert await fingerprints._video_phash(source, probed, settings=settings) == "0123456789abcdef"


async def test_the_index_walk_is_asked_of_the_pool(
    here_refused: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = Asked({probing.WORST_GAP.name: {"gap": 4000}})
    monkeypatch.setattr(steps, "POOL", pool)
    video = _with_an_index(tmp_path)
    source: Any = SimpleNamespace(asset=SimpleNamespace(media_type="video"), path=video)

    assert await probing._interleave_gap(source, "a") == 4000
    ((name, picture, params),) = pool.asked
    assert (name, picture) == (probing.WORST_GAP.name, None)
    assert Path(params["path"]) != video and not Path(params["path"]).exists()
    pool.answers[probing.WORST_GAP.name] = {"gap": None}
    assert await probing._interleave_gap(source, "a") is None

    # A file with no index to walk asks nothing.
    pool.asked.clear()
    for unread in (b"\x00", b"\x00\x00\x00\x08free"):
        video.write_bytes(unread)
        assert await probing._interleave_gap(source, "a") is None
    video.unlink()
    assert await probing._interleave_gap(source, "a") is None
    assert pool.asked == []


INDEX = b"\x00\x00\x00\x10moov\x00\x00\x00\x08free"


def _with_an_index(folder: Path) -> Path:
    """A file whose index sits after its media, as most are written."""
    video = folder / "v.mp4"
    video.write_bytes(b"\x00\x00\x00\x0cmdatabcd" + INDEX)
    return video


async def test_the_index_walk_holds_no_place_in_the_storages_lane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file is read in the lane and walked outside it: a preparation process slow to start
    would otherwise keep a reader of the share waiting, and be called a share gone quiet."""
    here: ContextVar[bool] = ContextVar("here", default=False)
    in_the_lane: dict[str, bool] = {}
    real = mp4.index_box

    @asynccontextmanager
    async def reading(path: Path) -> AsyncIterator[None]:
        token = here.set(True)
        try:
            yield
        finally:
            here.reset(token)

    def read(path: Path, size: int) -> tuple[bytes, mp4.Box] | None:
        in_the_lane["read"] = here.get()
        return real(path, size)

    class Pool:
        def run(self, _step: steps.Step, _picture: steps.Picture, params: Any) -> Any:
            in_the_lane["walked"] = here.get()
            return {"gap": len(Path(params["path"]).read_bytes())}

    monkeypatch.setattr(lanes, "reading", reading)
    monkeypatch.setattr(mp4, "index_box", read)
    monkeypatch.setattr(steps, "POOL", Pool())
    source: Any = SimpleNamespace(
        asset=SimpleNamespace(media_type="video"), path=_with_an_index(tmp_path)
    )

    assert await probing._interleave_gap(source, "a") == len(INDEX)
    assert in_the_lane == {"read": True, "walked": False}
