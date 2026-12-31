# SPDX-License-Identifier: AGPL-3.0-or-later
"""The switches, declared once at import so the settings screen can draw itself from them.

Every one of these is global to the install rather than per-user. Recognizing faces is a
capability the whole instance either has or does not, not a personal preference, and it is
admin-only for the same reason the curation screens are.

The first switch is different from the rest and is written that way on purpose. Nothing in this
feature runs, fetches, or writes anything until somebody turns it on: no model is loaded, no file
is downloaded, no row is written, on any path. It is a consent gate rather than a default that
happens to start off, because the thing it gates is a measurement of people's faces.
"""

from __future__ import annotations

from sift.kernel import measured, sampling
from sift.kernel.ml.offers import Offer, register_offer
from sift.kernel.ml.runtime import (
    DEFAULT_DEVICE,
    DEFAULT_DEVICE_SINCE,
    DEVICE_DISCLOSURE,
    DEVICE_HELP,
    DEVICE_LABELS,
    DEVICE_NOTES,
    DEVICES,
    device_refusal,
)
from sift.kernel.settings_registry import register_setting, remove_setting
from sift.kernel.sizes import size_said
from sift.slices.faces import tuning
from sift.slices.faces.runner import FEATURE
from sift.slices.faces.weights import NAMESPACE, download_bytes, pairing

ENABLED_KEY = "faces.enabled"
MODEL_KEY = "faces.model"
DEVICE_KEY = "faces.device"
EFFORT_KEY = "faces.effort"
QUALITY_KEY = "faces.minimum_quality"
#: Three removed settings: how sure a match must be to ask, how sure to add the name without
#: asking, and how many samples describe a person. They are `tuning.SUGGEST_CONFIDENCE`,
#: `tuning.AUTO_APPLY_CONFIDENCE` and `tuning.MATCH_GROUPS` now, fixed where they were measured. A
#: stored row for any of them is inert; each is declared removed so History still names it.
REMOVED_SUGGEST_KEY = "faces.match_confidence"
REMOVED_ATTACH_KEY = "faces.attach_confidence"
REMOVED_REFERENCE_GROUPS_KEY = "faces.reference_groups"
FILE_BUDGET_KEY = "faces.file_budget_seconds"
#: A removed setting, "Match again when People change" (`faces.rematch_on_change`): a re-match opens
#: no file and costs a fraction of a second, so every change to the people Sift knows re-matches
#: once. Declared removed so History still names a change made to it.
RETIRED_REMATCH_KEY = "faces.rematch_on_change"
BUDGET_KEY = "faces.machine_budget"
CORE_SHARE_KEY = "faces.core_share"
THREAD_COUNT_KEY = "faces.thread_count"
#: Whether a held entry of facial fingerprints that faces in the library match, and whose faces
#: are nobody's here, becomes a person on its own; off, the group is asked instead. Stored rather
#: than held by the pane, because turning it on also runs the pass for the entries already held
#: (`FACE_PEOPLE_FROM_FILES`, asked by `wiring/reactions.py`). The key is the one the earlier
#: "a person for each name" switch was stored under: on meant "make people from a file" then and
#: means it now, so a stored answer keeps its meaning and no step moves it.
PEOPLE_FROM_FILES_KEY = "faces.people_from_files"

#: Which pair of models to use. `accurate` is measurably better and is licensed for non-commercial
#: research by whoever publishes it; `permissive` is licensed so that anybody may use it for
#: anything. Sift ships neither: both are fetched by the person running it, on their terms.
MODELS = ("accurate", "permissive")

#: What the default family's models cost to download: the archives that come down, not the files
#: kept out of them. See `weights.download_bytes`.
_DEFAULT_DOWNLOAD = size_said(download_bytes(pairing("accurate")))

#: Named rather than numeric, because the numbers behind them are meaningless without the
#: measurements that produced them.
EFFORTS = ("fast", "balanced", "deep")
QUALITY_LEVELS = ("strict", "balanced", "lenient")
#: No "idle": "while you are not using Sift" would need the browser to define using it. A stored
#: "idle" reads back as the default, and the hub logs it. No overnight budget either: when
#: recognition runs is its task's When (`tasks.faces.when`, quiet hours).
BUDGETS = ("share", "threads")

#: 0 = let Sift decide, everywhere it appears. The same convention the rest of the app's
#: performance settings use.
AUTOMATIC = 0

#: Recognition's share on Automatic where no benchmark has measured it, in percent.
UNMEASURED_SHARE = 50


def resolve_core_share(raw: int) -> int:
    """Recognition's share in percent; for 0, the benchmark's, or half where none was measured."""
    return raw if raw > 0 else measured.number(CORE_SHARE_KEY) or UNMEASURED_SHARE


def scans_at_once(
    *,
    budget: str,
    core_share: int,
    threads: int,
    workers: int,
) -> int:
    """How many files may be examined for faces at the same time. Zero means not at present.

    **This is what "what share of the processor to use" actually does.** A share of the workers,
    since one scan is single-threaded; rounded down and never below one, since a small share asks
    for slow, not stopped. When it runs is the task's When. Never more than `workers`, the pool
    running NOW, so this share multiplies with the pool's step back.
    """
    if budget == "threads" and threads > 0:
        return max(1, min(threads, workers))
    return max(1, min(workers, (workers * resolve_core_share(core_share)) // 100))


def register() -> None:
    """Declare the face preferences. Called once, at import, by the slice package. The order is
    the order the screens draw them in."""
    _register_the_switch()
    _register_how_to_look()
    _register_removed_tuning()
    _register_limits_and_names()
    _register_device_use()
    register_offer(
        Offer(
            key="faces",
            feature="Faces",
            purpose="Uses facial recognition to find and group the faces in your library.",
            namespace=NAMESPACE,
            weights=pairing("accurate"),
            switch=ENABLED_KEY,
            device_key=DEVICE_KEY,
            chooses={MODEL_KEY: "accurate"},
            note=(
                "The license for the Accurate models only allows non-commercial research. You can"
                " choose Permissive, which allows any use, in Settings > Faces."
            ),
        )
    )


def _register_the_switch() -> None:
    """The consent switch and the models it downloads."""
    register_setting(
        key=ENABLED_KEY,
        scope="app",
        default=False,
        section="Identify",
        label="Use facial recognition",
        # Long on purpose: the one switch that starts measuring faces names what it downloads
        # and how much, the figure computed from the catalog (the archives that come down).
        disclosure=(
            "Sift doesn't include any facial recognition models. Click Download the models to"
            " download the default ones, InsightFace buffalo, from the insightface project on"
            f" GitHub. The download is about {_DEFAULT_DOWNLOAD}."
            " If the task runs as files are imported,"
            " turning this on also scans the files already in your library."
        ),
        # The promise stays in the help, which is always drawn: it is what decides the switch.
        help=(
            "Find the People in your files. Facial recognition runs on the computer running"
            " Sift, and your files never leave it."
        ),
        # Off until somebody says yes, here on the Identify pane: never being asked decides nothing.
    )
    register_setting(
        key=MODEL_KEY,
        scope="app",
        default="accurate",
        section="Identify",
        label="Recognition models",
        choices=MODELS,
        choice_labels=("Accurate", "Permissive"),
        choice_notes={
            "accurate": "Recognizes about 98 in 100 faces. The license only allows research use",
            "permissive": "Recognizes about 90 in 100 faces. The license allows any use",
        },
        help="Choose the facial recognition models. They have different accuracy and licenses.",
        disclosure=(
            "Accurate is only licensed for research, so you decide whether to use it."
            " If you change models, Sift processes the faces it saved again. Run Identify all"
            " files again to find more. Facial fingerprints from one model don't work with"
            " the other, so a Swap sends face pictures instead."
        ),
    )


def _register_how_to_look() -> None:
    """Where recognition runs, how thoroughly it looks, and the faces it accepts."""
    register_setting(
        key=DEVICE_KEY,
        scope="app",
        default=DEFAULT_DEVICE,
        default_since=DEFAULT_DEVICE_SINCE,
        section="Identify",
        label="Run recognition on",
        choices=DEVICES,
        choice_labels=DEVICE_LABELS,
        choice_notes=DEVICE_NOTES,
        # Refused in front of whoever picks it; a `refuse`, not a `validator`, which would also
        # rewrite the stored value on reading it back. See `device_refusal`.
        refuse=device_refusal(FEATURE),
        help=DEVICE_HELP,
        disclosure=DEVICE_DISCLOSURE,
    )
    register_setting(
        key=EFFORT_KEY,
        scope="app",
        default="balanced",
        section="Identify",
        label="How thorough",
        choices=EFFORTS,
        choice_labels=("Fast", "Balanced", "Deep"),
        # Every figure is the sampler's own. "Half" and "three times" are `EFFORT_LEVELS` and
        # `DEEP_FACTOR` below; a test holds both.
        choice_notes={
            "fast": "Checks half as many frames as Balanced, and finishes sooner",
            "balanced": f"Checks up to {sampling.MAX_FRAMES} frames in each video",
            "deep": (
                f"Checks three times as many frames, up to {sampling.MAX_FACE_FRAMES}, to find"
                " people shown briefly"
            ),
        },
        disclosure=(
            "Balanced checks one frame a second in clips up to "
            f"{int(sampling.FACE_DENSE_SECONDS)} seconds long, {sampling.FACE_DENSE_MOMENTS}"
            f" to {sampling.MAX_FRAMES} frames in videos up to "
            f"{int(sampling.FACE_SPREAD_SECONDS // 60)} minutes long, and "
            f"{sampling.MAX_FRAMES} frames in longer ones. Photos only need one check."
        ),
        help=(
            "Choose how many frames Sift checks in each video. Checking more frames finds"
            " more faces, but takes longer."
        ),
    )
    register_setting(
        key=QUALITY_KEY,
        scope="app",
        default="balanced",
        section="Identify",
        label="Minimum face quality",
        choices=QUALITY_LEVELS,
        choice_labels=("Strict", "Balanced", "Lenient"),
        # The bars are `QUALITY_BARS` below.
        choice_notes={
            "strict": f"Only sharp faces that look at the camera, at least {tuning.MIN_PIXELS}"
            " pixels wide",
            "balanced": (
                f"Skips most blurry or turned faces, and any under {tuning.MIN_PIXELS_ACCEPTED}"
                " pixels wide"
            ),
            "lenient": "Finds more faces, but makes more mistakes",
        },
        disclosure="Sift can mistake a blurry or turned face for someone else.",
        help=(
            "Choose how clear a face needs to be. Lower quality finds more faces, but makes"
            " more mistakes."
        ),
    )


def _register_removed_tuning() -> None:
    """The three match settings fixed in `tuning`, declared removed so History names them."""
    remove_setting(
        REMOVED_SUGGEST_KEY,
        label="Ask about a match above",
        why="Sift measures where a match is worth asking about, so there was nothing to tune.",
    )
    remove_setting(
        REMOVED_ATTACH_KEY,
        label="Add the name without asking above",
        why="Sift measures where a name is added without asking, so there was nothing to tune.",
    )
    remove_setting(
        REMOVED_REFERENCE_GROUPS_KEY,
        label="Face samples per Person",
        why="The measured default is right for every library it was tried on.",
    )


def _register_limits_and_names() -> None:
    """The time one file may take, and whether names from files become People."""
    register_setting(
        key=FILE_BUDGET_KEY,
        scope="app",
        default=AUTOMATIC,
        section="Identify",
        minimum=AUTOMATIC,
        maximum=600,
        unit="sec",
        label="Time limit for each file",
        automatic_label="Automatic",
        disclosure=("When the time runs out, Sift saves its progress and finishes the file later."),
        help="Limit how long Sift spends on one file, so long videos don't hold up the rest.",
    )
    remove_setting(
        RETIRED_REMATCH_KEY,
        label="Match again when People change",
        why=(
            "Every change to the named People matches faces again once, so there was "
            "nothing left to decide."
        ),
    )
    register_setting(
        key=PEOPLE_FROM_FILES_KEY,
        scope="app",
        default=True,
        section="Identify",
        label="Create People as faces are recognized",
        help=(
            "Add someone to People when their face matches a facial fingerprints file or a"
            " folder you imported."
        ),
        disclosure=(
            "This also applies to facial fingerprints you already imported. Sift matches"
            " faces, never only names. If the faces already belong to a Person, Sift adds the"
            " facial fingerprints to them. If you turn this off, you confirm each match first,"
            " and you always confirm People from a Swap."
        ),
        default_since="0.1.218",
    )


def _register_device_use() -> None:
    """How much of the device recognition uses, filed under Performance on Concurrency's page,
    beside the other answers about how hard Sift may push this device."""
    register_setting(
        key=BUDGET_KEY,
        scope="app",
        default="share",
        section="Performance",
        label="Facial recognition system usage",
        choices=BUDGETS,
        choice_labels=("Share", "Fixed number"),
        choice_notes={
            "share": "Uses the percentage you set below",
            "threads": "Checks the number of files you choose at the same time",
        },
        disclosure="To choose when facial recognition runs, use Tasks.",
        help="Choose how much of the computer running Sift facial recognition can use.",
    )
    register_setting(
        key=CORE_SHARE_KEY,
        scope="app",
        default=AUTOMATIC,
        default_since="0.2.9",
        section="Performance",
        minimum=AUTOMATIC,
        maximum=100,
        unit="%",
        label="Share of the computer running Sift to use",
        automatic_label="Automatic",
        disclosure=(
            "Automatic uses the benchmark's result, or half until you run the benchmark. In"
            " eco mode, this is a percentage of the lower limit in Settings > Performance >"
            " System resource usage in eco mode."
        ),
        help=(
            "Set how much of the computer facial recognition can use. Using all of it slows"
            " down your other apps."
        ),
    )
    register_setting(
        key=THREAD_COUNT_KEY,
        scope="app",
        default=AUTOMATIC,
        section="Performance",
        minimum=AUTOMATIC,
        maximum=64,
        label="Files processed at the same time",
        automatic_label="Automatic",
        disclosure=(
            "Sift uses this number even when the computer running Sift is busy. Only change"
            " it if you tested facial recognition yourself."
        ),
        help=(
            "Set how many files facial recognition processes at the same time when you choose"
            " Fixed number."
        ),
    )


# --- Turning the named choices into the numbers the pipeline uses --------------------------------
#
# One place, so a preset means the same thing to the sampler, the quality bar and the tests.


#: What each effort means: the depth a pass runs at, and the multiplier on the moment count. Depth
#: is kept underneath because it has an order: a deeper look at ONE file changes it, and a file
#: scanned deeply is left alone by a lesser sweep. The effort `fast` and the depth `fast` differ:
#: `balanced` also runs at depth `fast`, on all the moments.
EFFORT_LEVELS: dict[str, tuple[str, float]] = {
    "fast": ("fast", 0.5),
    "balanced": ("fast", 1.0),
    "deep": ("deep", 1.0),
}

#: What a deep pass multiplies the moment count by: three, because the moment cap swallows two on
#: the longest files and anything past three on every clip over twenty seconds.
DEEP_FACTOR = 3.0

#: What each quality level does to the three measurements a face is judged on: the fewest pixels
#: across, the least sharpness, and how square-on it has to be (`frontality`).
#:
#: **The pixel floor is 112 on strict and 96 on balanced and lenient**: 112 is the recognizer's own
#: input square, and a sharp, square-on face 96 across survives the stretch (see `tuning`). The real
#: trade is blur and angle: strict keeps only what is sharp and square-on, lenient finds more people
#: and makes more mistakes. A floor costs nothing at scan time, being a rejection taken first.
QUALITY_BARS: dict[str, tuple[int, float, float]] = {
    "strict": (tuning.MIN_PIXELS, 80.0, 0.45),
    "balanced": (tuning.MIN_PIXELS_ACCEPTED, 40.0, 0.30),
    "lenient": (tuning.MIN_PIXELS_ACCEPTED, 15.0, 0.15),
}
