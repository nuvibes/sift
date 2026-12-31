# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each figure on Insights counts, one sentence by its label, said one press away from it."""

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.access.sentences import Line, said

#: WHAT EACH FIGURE COUNTS, one sentence by the figure's label, said one press away from the figure
#: (`models.Figure.defines`). `test_statements` walks every label the page and the recaps draw.
DEFINITIONS: Mapping[str, str] = {
    "Viewed": (
        "The time you spent viewing files. A video counts after 30 seconds or a quarter of"
        " the video, whichever comes first. Each hour in Theater counts once, no matter how"
        " many cells were playing."
    ),
    "Viewed before": "Your viewing time in the previous period.",
    "Views": (
        "The number of times you viewed files outside Theater, plus the number of"
        " Theater walls you played."
    ),
    "First opened at": (
        "When you first started viewing that day, after a break of at least half an hour."
    ),
    "Daily average": "Your viewing time divided by the number of days so far in this period.",
    "Files opened": "The number of different files you opened outside Theater.",
    "Files you came back to": "Files you opened at least three times outside Theater.",
    "Photo Sets looked through": "Photo Sets with at least one file you viewed.",
    "In Theater": (
        "The time you spent in Theater. Each hour counts once, no matter how many cells"
        " were playing."
    ),
    "Theater views": "The number of Theater walls you played.",
    "Files in Theater": "The number of different files Theater played each day.",
    "Times you opened Sift": (
        "The number of times you started viewing after a break of at least half an hour."
    ),
    "Earliest start": (
        "The earliest time you started viewing, after a break of at least half an hour."
    ),
    "Latest finish": (
        "The latest time you stopped viewing. After midnight still counts as the evening before."
    ),
    "Rated": "The number of files you rated.",
    "Added to favorites": "The number of files you added to your Favorites.",
    "O count": "The number of times you used the O counter.",
    "Questions answered": (
        "The number of questions you answered on Organize, not including answers you undid."
    ),
    "Answered": "The number of questions you answered on Organize, not including answers you undid.",
    "Faces named": "The number of faces you named or confirmed on Organize.",
    "Files organized": "The number of files you added to a username or Site on Organize.",
    "Imported": "The number of files you imported each day.",
    "Files imported": "The number of files you imported each day.",
    "Deleted": "The number of files deleted from your library.",
    "Tasks": (
        "The time Sift spent on tasks. Tasks can run at the same time, so one day can"
        " have more than 24 hours."
    ),
    "Faces found": "The number of faces Sift found.",
    "Files fingerprinted": "The number of files Sift created fingerprints for, to detect duplicates.",
    "Views of the file": (
        "The number of times you viewed the file outside Theater. A video counts after 30"
        " seconds or a quarter of the video, whichever comes first."
    ),
    "Views that day": "The number of times you viewed the file on the day you first opened the file.",
    "Days away": "The number of days between your last two views of the file.",
    "Longest session": ("Your longest session in Sift on one device."),
    "Downloaded": "The total size of your finished downloads.",
    "Your session": "The time you spent in Sift on one device.",
    "Usual session": (
        "Your median session length on one device. Half of your sessions were shorter and"
        " half were longer."
    ),
}


def definition(label: str) -> Line | None:
    """What a figure of this label counts, or None for a label with no definition."""
    words = DEFINITIONS.get(label)
    return None if words is None else said(words)
