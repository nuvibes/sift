# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each mark means, for the tooltip beside it."""

from __future__ import annotations

from collections.abc import Mapping

# --- what each mark means, for the tooltip beside it ---------------------------------------------
#
# The server's, beside the sentences they describe, so a kind added here is a kind with words in
# the same edit, and no pause, cancel or finished task is told it was "Settled at the workbench,
# and it can be taken back".

#: What each kind's mark means, as a tooltip: what KIND of act the line is, not the line again.
MEANS: Mapping[str, str] = {
    "added": "Added to the library",
    "moved": "Moved to another folder",
    "renamed": "Renamed",
    "undone": "Undone",
    "decided": "Decided in Organize. You can undo the decision.",
    "named": "A Person was named",
    "tagged": "A Tag was added",
    "filed": "Sift added files to a username or Site",
    "enriched": "Details added from a stash-box",
    # A stash-box that matched nothing or holds a match still waiting, and AcoustID: each a service
    # somebody else runs.
    "asked": "Sift looked up details on a stash-box or AcoustID",
    "face_run": "Sift looked for faces",
    "pressed": "A task was run",
    # Not "from the faces you confirmed": a person is recognized from reference pictures too.
    "matched": "Recognized by Sift",
    "confirmed": "A face confirmed as a Person",
    "rejected": "A face marked as not a person",
    "copied_from": "Created from another file",
    "copied_into": "A new file was created from the file",
    "shared": "Shared with a guest, or kept private from one",
    "watermark": "Sift checked the picture for a watermark",
    "downloaded": "Downloaded",
    "download_failed": "Download failed",
    "ready": "Thumbnails and previews generated",
    "left_out": "Sift couldn't finish a task for the file",
    "face_off": "A face was removed or discarded",
    "ruled_out": "A Person was marked as not in files",
    "hidden": "Hidden",
    "kept_mine": "Your answer kept instead of a stash-box's",
    "taught": "Faces Sift uses to recognize a Person",
    "removed": "Removed",
    "revealed": "Unhidden",
    "edited": "Edited",
    "deleted": "Deleted",
    "merged": "Merged",
    "kept_local": "Stash-box lookups turned off",
    "allowed": "Stash-box lookups turned on",
    "kept_from_swaps": "Kept out of Swaps",
    "allowed_in_swaps": "Let into Swaps again",
    "scanned": "Fingerprints generated",
    "saved": "Saved to a device",
    "wall_sent": "A Theater wall sent to another device",
    "paused": "A download was paused",
    "resumed": "A paused download was started again",
    "cookies_saved": "Cookies were saved for a Site",
    "cookies_replaced": "A Site's cookies were replaced",
    "cookies_forgotten": "A Site's cookies were deleted",
    "canceled": "A download was canceled",
    "ran": "A task finished",
    # What KIND of act, as every row here says: the line itself names the source ("from AcoustID",
    # "from the same music as beach.mp4", "from Studio's page"), so the mark's words name all three rather
    # than saying the line again.
    "song_named": "A Song Sift named from a Site's page, AcoustID or another file with the same"
    " Song",
    "swap_started": "A Swap with another Sift started",
    "swap_ended": "A Swap with another Sift ended",
    "swap_waiting": "A Swap lost the connection and needs a new token",
    "swap_port": "A Swap reconnected with the same port or a new one",
    "swap_undone": "A Swap was undone, and the files from the Swap were removed",
    "swap_asked": "A guest asked for a Swap",
    "swap_withdrawn": "A guest withdrew a request for a Swap",
    "swap_declined": "A guest's request for a Swap was declined",
    "swap_put_back": "A declined request for a Swap is waiting for an answer again",
    "restored": "The library was restored from a backup",
    "adopted": "The library was created from a database file",
    "sharing_turned_on": "The computer running Sift started sharing the library on your network",
    "sharing_turned_off": "The computer running Sift stopped sharing the library on your network",
    "start_with_windows_on": "Sift set to start with Windows on the computer running Sift",
    "start_with_windows_off": "Sift no longer starts with Windows on the computer running Sift",
    "firewall_opened": "The firewall port opened on the computer running Sift",
    "storage_moved": "Sift data moved to another folder on the computer running Sift",
    "update_started": "A newer Sift started installing on the computer running Sift",
    "library_opened": "Another library opened on the computer running Sift",
    "restarted": "Sift restarted on the computer running Sift",
    "signed_in_outside": "An admin signed in from outside your network",
}

#: What the VERB that made a copy means, where the row says which verb it was.
_COPY_MEANS: Mapping[str, str] = {
    "trim": "A copy with the ends trimmed",
    "clip": "A clip from another file",
    "gif": "A GIF created from another file",
    "compress": "A smaller copy of another file",
    "crop": "A copy with the edges cropped",
    "rotate": "A rotated copy",
}


def means(kind: str, how: str | None = None, actor: str | None = None) -> str:
    """What one line's mark means. Your own act is said first: the ring around it is the one thing
    colour is spent on, and a ring nobody has been told about is a ring nobody reads."""
    if actor == "you":
        return "Done by you"
    return (_COPY_MEANS.get(how or "") if how else None) or MEANS.get(
        kind, "This version of Sift can't show this entry"
    )
