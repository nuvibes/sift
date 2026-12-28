# SPDX-License-Identifier: AGPL-3.0-or-later
"""The names a face decision is recorded under in History, and the act written into each receipt.

The service writes these receipts and the queues read them back, so both take the words from here
and a receipt is never written under one spelling and read under another.
"""

from __future__ import annotations

from sift.kernel.access.made_person import MADE_FOR_THIS as MADE_FOR_THIS

#: What the set-aside pile is called wherever a decision about it is recorded.
FACE_QUEUE = "ignored"

#: Somebody agreeing with a run of matches: undone back to matches, while a receipt with no act
#: (Sift's own run) comes off the file.
AGREED_WITH_MATCHES = "agreed-with-matches"

#: Somebody agreeing with every proposal for one person in one press: undone back to waiting to be
#: answered, since a proposal was Sift asking.
AGREED_WITH_PROPOSALS = "agreed-with-proposals"

#: Somebody refusing a run of faces for one person in one press, proposals and matches alike: the
#: state each goes back to is in the payload per face.
REFUSED_FACES = "refused-faces"

#: A re-match withdrawing questions whose likeness fell under the asking line, the one act nobody
#: pressed. Undo puts each back at the confidence it had.
STOPPED_ASKING = "stopped-asking"

#: Yes on a "these groups may be her" card: undone by taking the name off every face of those groups
#: and grouping them again (`FaceService.unname_groups`).
NAMED_GROUPS = "named-groups"


#: Sift naming the groups clearly somebody's: undone back to nobody, never to a question.
NAMED_FROM_GROUPS = "named-from-groups"

#: No on that card. Not `REFUSED_FACES`, whose undo puts a name back: these faces carried nobody, so
#: undo only forgets the refusals (`FaceService.unrefuse_groups`).
REFUSED_GROUPS = "refused-groups"

#: The record of who Sift decided somebody is.
IDENTIFIED_QUEUE = "identified"

#: The one-time reconcile of names a question put on a file; final, unlike `IDENTIFIED_QUEUE`.
ASKED_ONLY_QUEUE = "asked-only"

#: A run of the starters work (`FACE_STARTERS`); `jobs.StarterRecords` takes one back.
STARTERS_QUEUE = "starters"

#: A stash-box asking whether a file's one face is somebody; final, since answering takes it back.
BOX_QUESTIONS_QUEUE = "box-questions"

#: A held entry of facial fingerprints given to a person or made into one (`service_fingerprints`).
FINGERPRINTS_QUEUE = "fingerprints"

#: Two people said to be different people (`service_pairs`).
DIFFERENT_PEOPLE_QUEUE = "different-people"

#: A waiting entry of facial fingerprints somebody removed (`WaitingMixin.remove_waiting`); final.
FINGERPRINTS_REMOVED_QUEUE = "fingerprints-removed"

#: A rescan's less sure look at faces Sift had named, now questions; undone back to matches.
NO_LONGER_SURE = "no-longer-sure"

#: Sift learning from faces it named: undone by taking those pictures out, the names kept.
LEARNED_FROM = "learned-from"

#: Named faces a rescan found no more; final.
NOT_FOUND_AGAIN = "not-found-again"
