# SPDX-License-Identifier: AGPL-3.0-or-later
"""One History line's group of filings as an address, and the condition it stands for."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sift.kernel.access.constraints import Where
from sift.kernel.access.filter_parts import ConstraintError

# --- one filing, a History line's count, as an address (History and search import neither) ---

FILING_PARAMETERS: dict[str, tuple[str, str]] = {
    "filed": ("filed_under", "filed_under_box"),
    "tagged": ("tagged_with", "tagged_with_box"),
    "named": ("named_as", "named_as_box"),
}

#: The source a stash-box writes, and the only one a filing's box is asked of.
BOX_SOURCE = "stash_box"

_FILING_SEPARATOR = "~"
_FILING_SUBJECT = re.compile(r"^[^~\s]{1,200}$")
_FILING_SOURCE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_FILING_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EPOCH = date(1970, 1, 1)


@dataclass(frozen=True, slots=True)
class Filing:
    """One History line's group: `<id>~<source>~<day>`, with `~<box>` where a stash-box did it.
    An empty source, day or box is a real line with its own count; the day is the local one."""

    parameter: str
    subject: str
    source: str | None
    day: int | None
    box: str | None = None

    def __post_init__(self) -> None:
        if self.parameter not in FILING_PARAMETERS:
            raise ConstraintError(f"{self.parameter!r} is not a filing")
        if not _FILING_SUBJECT.match(self.subject):
            raise ConstraintError("a filing names one thing by its id")
        if self.source is not None and not _FILING_SOURCE.match(self.source):
            raise ConstraintError(f"{self.source!r} is not a source")
        if self.box is not None and (self.source != BOX_SOURCE or not self.box.strip()):
            raise ConstraintError("only a stash-box filing names a box")

    @property
    def value(self) -> str:
        """The spelling in an address. `read` of this is this filing again."""
        day = "" if self.day is None else (_EPOCH + timedelta(days=self.day)).isoformat()
        parts = [self.subject, self.source or "", day]
        if self.box is not None:
            parts.append(self.box)
        return _FILING_SEPARATOR.join(parts)

    @classmethod
    def read(cls, parameter: str, value: str) -> Filing | None:
        """The filing an address names, or None, which the caller answers with matching nothing."""
        parts = value.split(_FILING_SEPARATOR, 3)
        if len(parts) < 3:
            return None
        subject, source, day = parts[0], parts[1], parts[2]
        box = parts[3] if len(parts) == 4 else None
        number: int | None = None
        if day:
            if not _FILING_DATE.match(day):
                return None
            try:
                number = (date.fromisoformat(day) - _EPOCH).days
            except ValueError:
                return None
        try:
            return cls(parameter, subject, source or None, number, box)
        except ConstraintError:
            return None

    @property
    def where(self) -> Where:
        """The condition: exactly the rows this line counted, inside the viewer's own scope."""
        plain, boxed = FILING_PARAMETERS[self.parameter]
        if self.source == BOX_SOURCE:
            return Where(boxed, (self.subject, self.day, self.box))
        return Where(plain, (self.subject, self.source, self.day))
