# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each figure on Insights counts, one sentence by its label, said one press away from it."""

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.access.sentences import Line, said

#: WHAT EACH FIGURE COUNTS, one sentence by the figure's label, said one press away from the figure
#: (`models.Figure.defines`). `test_statements` walks every label the page and the recaps draw.
DEFINITIONS: Mapping[str, str] = {
    "Viewed": (
        "Time you spent viewing files. A video counts after you view a quarter of the video or 30 "
        "seconds, whichever comes first. Each hour in Theater counts once, however many cells "
        "played."
    ),
    "Viewed before": "Time viewed in the period before, counted the same way.",
    "Views": (
        "One for each time you viewed any file outside Theater, and one for each Theater wall that "
        "played."
    ),
    "First opened at": "When you first started viewing that day, after half an hour away or more.",
    "Daily average": "Time viewed, divided by the days Sift has counted so far in the period.",
    "Files opened": "Files you opened outside Theater, each counted once.",
    "Files you came back to": "Files you opened three times or more outside Theater.",
    "Photo Sets looked through": "Photo Sets with at least one file you viewed.",
    "In Theater": (
        "Each hour a Theater wall played counts once, however many cells played. A wall with "
        "nothing playing counts nothing."
    ),
    "Theater views": "Theater walls that played. A wall with nothing playing isn't counted.",
    "Files in Theater": "Files a Theater wall played, counted once a day.",
    "Times you opened Sift": "Each time you started viewing after half an hour away or more.",
    "Earliest start": "The earliest time you started viewing, after half an hour away or more.",
    "Latest finish": (
        "The latest time you stopped viewing. A finish after midnight counts for the evening "
        "before."
    ),
    "Rated": "Files whose rating you changed, each counted once.",
    "Added to favorites": "Files you added to your favorites, each counted once.",
    "O count": "Each press of O that raised the O count.",
    "Questions answered": "Answers you gave on Organize. An answer you undid isn't counted.",
    "Answered": "Answers you gave on Organize. An answer you undid isn't counted.",
    "Faces named": "Faces you named on Organize, and matches you confirmed.",
    "Files organized": "Files you added to a username or a Site on Organize, each counted once.",
    "Imported": "Files added to your library, counted on the day of the import.",
    "Files imported": "Files added to your library, counted on the day of the import.",
    "Deleted": "Files deleted from your library that you could see.",
    "Tasks": (
        "Time Sift's tasks worked. Tasks can run side by side, so one day can hold more than 24 hours."
    ),
    "Faces found": "Faces Sift found in the files.",
    "Files fingerprinted": "Files Sift created a fingerprint for, so Sift can find copies of the files.",
    "Views of the file": (
        "Times you viewed the file outside Theater. A video counts after you view a quarter of "
        "the video or 30 seconds, whichever comes first."
    ),
    "Views that day": "Times you viewed the file on the first day you opened the file.",
    "Days away": "Days between your last two views of the file.",
    "Longest session": (
        "The longest you stayed in Sift in one session on one device, counting the pages and files "
        "on screen."
    ),
    "Downloaded": "The size of the downloads that finished.",
    "Your session": "Your time in Sift on one device, counting the pages and files on screen.",
    "Usual session": (
        "A typical session in Sift on one device. Half of your sessions were shorter, and half "
        "were longer."
    ),
}


def definition(label: str) -> Line | None:
    """What a figure of this label counts, or None for a label with no definition."""
    words = DEFINITIONS.get(label)
    return None if words is None else said(words)
