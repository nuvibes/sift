# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tool stays confined when its output is named past Windows' limit, in either form of a path."""

from __future__ import annotations

import os
import subprocess as std
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.kernel import subprocess as sp
from sift.kernel import subprocess_confine as confine
from sift.kernel.config import vendored_tool
from sift.kernel.long_paths import listed, open_whole, system_path, system_tree
from sift.testing.short_paths import long_paths_really_off

FFMPEG = vendored_tool("ffmpeg")
DEEP = "d" * 110

windows = pytest.mark.skipif(sys.platform != "win32", reason="confinement is a Windows token")
with_vendored = pytest.mark.skipif(
    not Path(FFMPEG).is_absolute(), reason="needs the shipped ffmpeg"
)
Form = Callable[[Path], str]
in_each_form = pytest.mark.parametrize("form", [str, system_tree], ids=["ordinary", "extended"])


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> confine._State:
    fresh = confine._State()
    monkeypatch.setattr(confine, "_STATE", fresh)
    return fresh


@pytest.fixture
def off() -> Iterator[None]:
    with long_paths_really_off():
        yield


def _deep(folder: Path) -> Path:
    made = folder / DEEP / DEEP
    os.makedirs(system_tree(made))
    assert len(str(made)) > 260
    return made


def _names(folder: Path) -> list[str]:
    return sorted(one.name for one, _entry in listed(folder))


def _low_may_write(path: Path) -> bool:
    """Whether a confined child of Sift's own Python can add to the file."""
    with confine.confining():
        done = std.run(
            [
                *(sys.executable, "-I", "-c", "import sys; open(sys.argv[1], 'ab').write(b'x')"),
                system_tree(path),
            ],
            capture_output=True,
            timeout=60,
        )
    return done.returncode == 0


async def _draw(to: str, *more: str) -> sp.SubprocessResult:
    source = ["-f", "lavfi", "-i", "testsrc=size=64x64:rate=5", "-t", "1"]
    return await sp.run([FFMPEG, "-v", "error", *source, *more, to], time_limit=60)


# --- what a share is --------------------------------------------------------------------------


@windows
@pytest.mark.parametrize(
    ("path", "remote"),
    [
        ("\\\\?\\C:\\Films\\a.mp4", False),
        ("//?/C:/Films/a.mp4", False),
        ("\\\\?\\Volume{0f1e}\\Films\\a.mp4", False),
        ("\\\\?\\Z:\\Films\\a.mp4", True),
        ("\\\\?\\UNC\\nas\\media\\a.mp4", True),
        ("\\\\nas\\media\\a.mp4", True),
        ("//nas/media/a.mp4", True),
    ],
)
def test_a_share_is_told_by_what_the_path_stands_for(
    monkeypatch: pytest.MonkeyPatch, path: str, remote: bool
) -> None:
    calls = SimpleNamespace(GetDriveTypeW=lambda root: 4 if root.startswith("Z:") else 3)
    monkeypatch.setattr(confine, "_api", lambda: (calls, calls))
    monkeypatch.setattr(confine, "real_path", Path)
    assert confine.is_remote(Path(path)) is remote
    assert confine._names_a_share(path) is remote


@windows
def test_a_link_to_a_share_is_followed_past_the_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, off: None
) -> None:
    folder = _deep(tmp_path)
    asked: list[Path] = []

    def followed(path: Path) -> Path:
        asked.append(path)
        return Path("\\\\nas\\media")

    monkeypatch.setattr(confine, "real_path", followed)
    assert confine.is_remote(folder / "a.jpg")
    assert asked == [folder]


# --- a run ------------------------------------------------------------------------------------


@windows
@with_vendored
@in_each_form
async def test_a_deep_output_is_written_confined_and_closed_again(
    form: Form, tmp_path: Path, state: confine._State, off: None
) -> None:
    folder = _deep(tmp_path)
    still = folder / "still.jpg"
    done = await _draw(form(still), "-frames:v", "1")
    assert done.returncode == 0, done.stderr
    assert os.stat(system_path(still)).st_size > 0
    assert state.lost == {}
    assert not _low_may_write(still)

    frames = folder / "frames"
    os.mkdir(system_path(frames))
    done = await _draw(form(frames / "f-%03d.jpg"))
    assert done.returncode == 0, done.stderr
    assert _names(frames) == [f"f-{number:03d}.jpg" for number in range(1, 6)]
    assert state.lost == {}
    assert not _low_may_write(frames / "f-001.jpg")


@windows
@with_vendored
@in_each_form
async def test_a_deep_folder_that_takes_no_label_gets_its_output_staged(
    form: Form, modify_only: Path, state: confine._State, off: None
) -> None:
    folder = _deep(modify_only)
    done = await _draw(form(folder / "still.jpg"), "-frames:v", "1")
    assert done.returncode == 0, done.stderr
    assert state.lost == {}
    assert _names(folder) == ["still.jpg"]


@windows
@with_vendored
async def test_an_output_that_fits_is_staged_where_its_staging_does_not(
    modify_only: Path, state: confine._State, off: None
) -> None:
    folder = modify_only / ("s" * (236 - len(str(modify_only)) - 1))
    folder.mkdir()
    still = folder / ("a" * 14 + ".jpg")
    assert len(str(still)) == 255
    done = await _draw(str(still), "-frames:v", "1")
    assert done.returncode == 0, done.stderr
    assert state.lost == {}
    assert _names(folder) == [still.name]


@windows
@with_vendored
async def test_an_extended_output_whose_name_ends_in_a_dot_is_not_written(tmp_path: Path) -> None:
    """Windows drops that dot from an ordinary path, so the file opened to the tool is another."""
    folder = tmp_path / "out"
    folder.mkdir()
    done = await _draw(f"\\\\?\\{folder}\\still.jpg.", "-frames:v", "1", "-f", "mjpeg")
    assert done.returncode != 0
    assert _names(folder) == []


@windows
@in_each_form
def test_a_deep_output_is_open_to_a_confined_tool_only_while_it_runs(
    form: Form, tmp_path: Path, state: confine._State, off: None
) -> None:
    out = _deep(tmp_path) / "a.jpg"
    chosen, confined, opened = confine.prepare(
        [sys.executable, "-I", "-c", "", form(out)], confined=True, writes=[out]
    )
    assert confined and opened is not None and chosen.writes == (out,)
    assert opened.labelled == [out] and state.lost == {}
    assert _low_may_write(out)
    confine.close_outputs(opened)
    assert not _low_may_write(out)


@windows
def test_a_staged_output_is_known_in_either_form(
    monkeypatch: pytest.MonkeyPatch, modify_only: Path, state: confine._State, off: None
) -> None:
    """The caller names what is written in one form and the argument carries the other."""
    out = _deep(modify_only) / "a.jpg"
    monkeypatch.setattr(confine, "available", lambda *_: True)
    chosen, confined, opened = confine.prepare(
        [sys.executable, "-I", "-c", "", system_tree(out)], confined=True, writes=[out]
    )
    assert confined and opened is not None and state.lost == {}
    staged = opened.instead[out]
    assert not str(staged).startswith("\\\\?\\")
    assert chosen.argv[-1] == system_tree(staged)
    with open_whole(staged, "wb") as writing:
        writing.write(b"drawn")
    confine.close_outputs(opened)
    with open_whole(out, "rb") as reading:
        assert reading.read() == b"drawn"
    assert _names(out.parent) == ["a.jpg"]
