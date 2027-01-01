# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from sift.kernel.wire import Wire

MOST_UNTICKED = 10_000


class SelectionAsked(Wire):
    """A selection Sift keeps, less the files unticked since it was made."""

    id: str
    except_ids: list[str] = Field(default=[], max_length=MOST_UNTICKED)


class FilesAsked(Wire):
    asset_ids: list[str] = Field(default=[])
    selection: SelectionAsked | None = None

    @model_validator(mode="after")
    def _one_of_them(self) -> Self:
        if bool(self.asset_ids) == (self.selection is not None):
            raise ValueError("name some files or a selection, and not both")
        return self
