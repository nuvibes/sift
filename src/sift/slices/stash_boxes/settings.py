# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stash-box switches, and one rule per field they can fill in, generated from the record registry."""

from __future__ import annotations

from sift.kernel.enrichment import DEFAULT_STRATEGY, Strategy, strategy_key
from sift.kernel.records import Subject, fields_of
from sift.kernel.seams import SettingsSeam
from sift.kernel.settings_registry import ReadBy, register_setting
from sift.slices.stash_boxes.known_boxes import KNOWN_BOXES

SECTION = "Stash-boxes"

#: Whether files are matched against the stash-boxes at all: a consent gate for sending fingerprints.
SCAN_KEY = "stash_boxes.scan"
#: Whether NEW files are asked about on their own; `SCAN_KEY` still decides whether at all.
ASK_NEW_FILES_KEY = "stash_boxes.ask_new_files"

#: Whether an exact-hash match applies itself on a run nobody pressed (see `apply_for`).
AUTO_APPLY_KEY = "stash_boxes.apply_certain"

#: Whether a record shows every field a stash-box can fill in; display only, nothing stored changes.
SHOW_EVERY_FIELD_KEY = "records.show_every_field"

#: The kinds an unattended run may create when new, each with its own switch.
INVENTABLE: tuple[Subject, ...] = (Subject.PERSON, Subject.SITE, Subject.TAG)


def invent_key(subject: Subject) -> str:
    """The switch for one kind, built so its key is spelled in one place."""
    return f"stash_boxes.invent.{subject.value}"


_INVENT_LABEL = {
    Subject.PERSON: "People",
    Subject.SITE: "Sites",
    Subject.TAG: "Tags",
}


async def may_invent(settings: SettingsSeam) -> frozenset[str]:
    """Which kinds an unattended run may create; the one reader of the three switches."""
    allowed: set[str] = set()
    for subject in INVENTABLE:
        if bool(await settings.get_app(invent_key(subject))):
            allowed.add(subject.value)
    return frozenset(allowed)


def _invent_switches() -> None:
    for subject in INVENTABLE:
        register_setting(
            key=invent_key(subject),
            scope="app",
            default=True,
            section=SECTION,
            # Six words at most, as a settings label gets.
            label=f"Create new {_INVENT_LABEL[subject]}",
            disclosure=(
                "This only applies to automatic lookups and Auto-enrich. If you turn it off, Sift"
                " skips names that aren't in your library. Matches you confirm yourself always"
                " create what you select."
            ),
            help=(
                f"Create new {_INVENT_LABEL[subject]} from a stash-box if they aren't in your"
                " library yet."
            ),
        )


#: Which stash-box the unattended passes ask, by the box's own word; empty asks every switched-on
#: box. Sift's own passes are not narrowed by it.
AUTO_BOX_KEY = "stash_boxes.auto_box"

_AUTO_BOX_WORDS = ("", *(word for word, _spelling in KNOWN_BOXES))
_AUTO_BOX_LABELS = ("All stash-boxes", *(spelling for _word, spelling in KNOWN_BOXES))


async def auto_box(settings: SettingsSeam) -> str | None:
    """Which box the unattended passes may ask, or None for every switched-on one."""
    held = str(await settings.get_app(AUTO_BOX_KEY) or "").strip().lower()
    return held or None


#: The word a press sends for every switched-on box; an absent word means the setting.
EVERY_BOX = "all"


#: What a press says when every stash-box is off, and when the one it would ask is.
EVERY_BOX_OFF = "All of your stash-boxes are off. Turn one on in Settings > Stash-boxes."
#: What a press says when enriching itself (`SCAN_KEY`) is off.
ENRICHING_OFF = "Stash-box enrichment is off. Turn it on in Settings > Stash-boxes."
CHOSEN_BOX_OFF = (
    "That stash-box is off. Turn it on or choose another one in Settings > Stash-boxes."
)


async def box_for(settings: SettingsSeam, named: str | None) -> str:
    """Which box a press asks, resolved once at the route: a box's word, `EVERY_BOX`, or the setting."""
    word = str(named or "").strip().lower()
    if word == EVERY_BOX:
        return ""
    if word:
        return word
    return await auto_box(settings) or ""


#: How far apart two lengths may be and still be the same release, in seconds.
DURATION_KEY = "stash_boxes.duration_tolerance_s"
DURATION_DEFAULT_S = 10

STRATEGIES = tuple(one.value for one in Strategy)
STRATEGY_LABELS = (
    "Leave alone",
    "Fill in missing details",
    "Replace existing details",
)
#: What each does, as `kernel.enrichment.decide` does it: merge asks rather than overwrite.
STRATEGY_NOTES = {
    Strategy.IGNORE.value: "Doesn't save anything from the stash-box",
    Strategy.MERGE.value: "Fills in empty details and adds to lists. Asks before it replaces yours",
    Strategy.OVERWRITE.value: "Replaces your details with the stash-box's",
}

#: Subjects with per-field rules; no stash-box says anything about a collection or a photo set.
ENRICHED: tuple[Subject, ...] = (Subject.PERSON, Subject.SITE, Subject.TAG, Subject.ASSET)

_CALLED = {
    Subject.PERSON: "a Person",
    Subject.SITE: "a Site",
    Subject.TAG: "a Tag",
    Subject.ASSET: "a file",
}


def _switches() -> None:
    register_setting(
        key=SCAN_KEY,
        scope="app",
        default=False,
        section=SECTION,
        label="Enrich your library with stash-boxes",
        disclosure=(
            "A stash-box is an online database that identifies adult videos and the people in"
            " them. Sift sends each file's fingerprint, never the file itself, and adds"
            " details from any match to your library."
        ),
        help=(
            "Look up your files on your stash-boxes and fill in their details. You need an"
            " API key for each stash-box."
        ),
        # Not asked at first run: nothing runs until a box is added.
    )
    # The schedule is `tasks.enrichment.when`; this key stays as the name the sweep asks by.
    register_setting(
        key=AUTO_APPLY_KEY,
        scope="app",
        default=True,
        section=SECTION,
        label="Confirm exact matches automatically",
        disclosure=(
            "This only applies to lookups Sift starts automatically, such as for new files."
            " Auto-enrich always confirms exact matches when you run it yourself. You can"
            " review other matches in Organize."
        ),
        help="Automatically save the details of exact matches.",
    )
    _record_switches()


def _record_switches() -> None:
    register_setting(
        key=SHOW_EVERY_FIELD_KEY,
        # Per user: it stores and requests nothing.
        scope="user",
        # A stored value stands; only one never stored follows the default.
        default=True,
        section="Appearance",
        label="Show all details",
        # Read by the browser only.
        read_by=ReadBy.CLIENT,
        disclosure=(
            "If you turn this off, Sift only shows the main details. This doesn't delete anything."
        ),
        help="Show details that usually only come from a stash-box, such as eye color and height.",
        default_since="0.1.218",
    )
    register_setting(
        key=AUTO_BOX_KEY,
        scope="app",
        default="",
        section=SECTION,
        choices=_AUTO_BOX_WORDS,
        choice_labels=_AUTO_BOX_LABELS,
        # The named boxes say what they are; only "every box" needs saying which.
        choice_notes={"": "Every stash-box you've turned on"},
        label="Auto-enrich using",
        disclosure=(
            "This doesn't turn off your other stash-boxes, and you can still search them yourself."
        ),
        help=("Choose the default stash-box for automatic lookups and Auto-enrich."),
    )
    register_setting(
        key=DURATION_KEY,
        scope="app",
        default=DURATION_DEFAULT_S,
        section=SECTION,
        label="Maximum difference in length",
        minimum=0,
        maximum=600,
        unit="sec",
        disclosure=(
            "Copies of the same video have about the same length, so this prevents matches"
            " with a different cut of the video."
        ),
        help="Ignore matches if the difference in length is greater than this.",
    )


def _rules() -> None:
    for subject in ENRICHED:
        for one in fields_of(subject):
            if not one.imported:
                continue
            register_setting(
                key=strategy_key(subject, one.key),
                scope="app",
                default=DEFAULT_STRATEGY.value,
                section=SECTION,
                # The field's own name: the subject is the group heading above it.
                label=one.label,
                choices=STRATEGIES,
                choice_labels=STRATEGY_LABELS,
                choice_notes=STRATEGY_NOTES,
                # One short line the screen does not draw; the menu's notes explain the choices.
                help=(
                    f"Choose what happens when a stash-box has this detail for {_CALLED[subject]}."
                ),
            )


_switches()
_invent_switches()
_rules()
