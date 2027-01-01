# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.enrichment import DEFAULT_STRATEGY, Strategy, strategy_key
from sift.kernel.records import Subject, fields_of
from sift.kernel.seams import SettingsSeam
from sift.kernel.settings_registry import ReadBy, register_setting
from sift.slices.stash_boxes.known_boxes import KNOWN_BOXES

SECTION = "Stash-boxes"

SCAN_KEY = "stash_boxes.scan"
ASK_NEW_FILES_KEY = "stash_boxes.ask_new_files"

AUTO_APPLY_KEY = "stash_boxes.apply_certain"

SHOW_EVERY_FIELD_KEY = "records.show_every_field"

INVENTABLE: tuple[Subject, ...] = (Subject.PERSON, Subject.SITE, Subject.TAG)


def invent_key(subject: Subject) -> str:
    return f"stash_boxes.invent.{subject.value}"


_INVENT_LABEL = {
    Subject.PERSON: "People",
    Subject.SITE: "Sites",
    Subject.TAG: "Tags",
}


async def may_invent(settings: SettingsSeam) -> frozenset[str]:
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


AUTO_BOX_KEY = "stash_boxes.auto_box"

_AUTO_BOX_WORDS = ("", *(word for word, _spelling in KNOWN_BOXES))
_AUTO_BOX_LABELS = ("All stash-boxes", *(spelling for _word, spelling in KNOWN_BOXES))


async def auto_box(settings: SettingsSeam) -> str | None:
    held = str(await settings.get_app(AUTO_BOX_KEY) or "").strip().lower()
    return held or None


EVERY_BOX = "all"


EVERY_BOX_OFF = "All of your stash-boxes are off. Turn one on in Settings > Stash-boxes."
ENRICHING_OFF = "Stash-box enrichment is off. Turn it on in Settings > Stash-boxes."
CHOSEN_BOX_OFF = (
    "That stash-box is off. Turn it on or choose another one in Settings > Stash-boxes."
)


async def box_for(settings: SettingsSeam, named: str | None) -> str:
    word = str(named or "").strip().lower()
    if word == EVERY_BOX:
        return ""
    if word:
        return word
    return await auto_box(settings) or ""


DURATION_KEY = "stash_boxes.duration_tolerance_s"
DURATION_DEFAULT_S = 10

STRATEGIES = tuple(one.value for one in Strategy)
STRATEGY_LABELS = (
    "Leave alone",
    "Fill in missing details",
    "Replace existing details",
)
STRATEGY_NOTES = {
    Strategy.IGNORE.value: "Doesn't save anything from the stash-box",
    Strategy.MERGE.value: "Fills in empty details and adds to lists. Asks before it replaces yours",
    Strategy.OVERWRITE.value: "Replaces your details with the stash-box's",
}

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
    )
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
        scope="user",
        default=True,
        section="Appearance",
        label="Show all details",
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
                label=one.label,
                choices=STRATEGIES,
                choice_labels=STRATEGY_LABELS,
                choice_notes=STRATEGY_NOTES,
                help=(
                    f"Choose what happens when a stash-box has this detail for {_CALLED[subject]}."
                ),
            )


_switches()
_invent_switches()
_rules()
