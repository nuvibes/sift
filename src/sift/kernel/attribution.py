# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a face pass knows about a folder, said in terms the rest of the app can use.

Shared by the feature that reads folders for names and the one that finds faces, which may not
import each other, and kept out of the seams package, which holds interfaces only. A reader of
folder names is told counts and ids; taking somebody off a file carries rows it never reads.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class FolderFaces:
    """What was found in the faces of one folder's files.

    `looked_at` counts files a pass finished and `with_faces` those holding a face. Both zero means
    not looked at; all looked at with no faces means nobody's face is here. Only the second is a
    suggestion, or a new library would produce thousands of guesses in its first hour.
    """

    looked_at: int = 0

    with_faces: int = 0

    #: Open, unnamed groups by how many of its files each is in; a set-aside one proves nothing.
    piles: dict[str, int] = field(default_factory=dict)

    #: People already named in these files by recognition, against how many files each is in.
    named: dict[str, int] = field(default_factory=dict)

    #: One face to draw per group in `piles`, so "is this her" needs no second question.
    portraits: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class OddFilesOut:
    """A page of a folder's files with none of its leading group's faces, as a viewer may see."""

    files: list[str] = field(default_factory=list)

    total: int = 0  # Of every page.

    looked_at: int = 0

    #: The open, unnamed group in the most of the folder's files; none where it has no group.
    leading: str | None = None

    portraits: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class FacesUnnamed:
    """What taking somebody off files took from the faces naming them there."""

    files: list[str] = field(default_factory=list)

    #: Every row that went, whole, as an Undo puts it back.
    kept: list[dict[str, object]] = field(default_factory=list)
    starters: list[str] = field(default_factory=list)

    def keep(self, row: dict[str, object], asset_id: object, face: object) -> None:
        self.kept.append({**row, "asset": str(asset_id), "face": face})


@dataclass(frozen=True, slots=True)
class FolderStamp:
    """Numbers that move when a folder's faces do, so a pass knows which folders to read again."""

    tracks: int = 0
    looked_at: int = 0
    latest: int = 0

    def as_text(self) -> str:
        return f"{self.tracks}:{self.looked_at}:{self.latest}"
