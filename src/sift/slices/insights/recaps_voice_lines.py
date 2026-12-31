# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every phrasing a recap card can lead with, by kind.

A phrasing is a headline of two to five words and a context of one or two short sentences. Its
`story` is the condition its figures must tell (`recaps_voice_facts`); one with no story fits any
figures that fill its slots. A slot is a word in braces, filled from the card's figures.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Phrasing:
    id: str
    headline: str
    context: str
    story: str = ""


def _kind(name: str, *lines: tuple[str, str, str, str]) -> tuple[Phrasing, ...]:
    return tuple(
        Phrasing(f"{name}.{one}", head, context, story) for one, story, head, context in lines
    )


#: The stories told before any other a card's figures tell: the reader against their own usual.
FIRST: Mapping[str, frozenset[str]] = {
    "sift_did": frozenset({"day_quiet", "quiet", "big"}),
    "theater": frozenset({"more"}),
    "when": frozenset({"day_near", "day_far", "day_same", "moved"}),
}


#: The stories a period still in progress may tell, by kind: what the days so far already make
#: true and no later day can undo. A kind not here keeps to its fact sentence until it ends.
HOLDS_SO_FAR: Mapping[str, frozenset[str]] = {
    # Shares of the days so far, said as such, and a total that only grows.
    "headline": frozenset({"", "theater", "video", "pictures", "even", "long"}),
    # A day already past its usual; a lighter one is not known yet. A longer period is compared
    # only once it has ended (`statements.compared`).
    "compared": frozenset({"day_big", "day_up"}),
}


LINES: Mapping[str, tuple[Phrasing, ...]] = {
    "headline": _kind(
        "headline",
        ("cover", "", "Your {title}", "You viewed files for {total}. Most of that was {lead}."),
        (
            "here",
            "",
            "A look at your {noun}",
            "You viewed files for {total}, and {lead_share} was {lead}.",
        ),
        (
            "theater",
            "theater",
            "A Theater {noun}",
            "You spent {theater} in Theater and {rest} outside Theater.",
        ),
        (
            "video",
            "video",
            "A {noun} of videos",
            "You spent {video} on videos and {image} on pictures.",
        ),
        (
            "pictures",
            "pictures",
            "A {noun} of pictures",
            "You spent {image} on pictures and {video} on videos.",
        ),
        ("even", "even", "Half and half", "You spent {a} on {a_kind} and {b} on {b_kind}."),
        ("long", "long", "Quite a {noun}", "You viewed files for {total}. That's {long}."),
    ),
    "compared": _kind(
        "compared",
        (
            "day_big",
            "day_big",
            "A big {weekday}",
            "You viewed files for {now}. You usually spend about {usual}.",
        ),
        (
            "day_up",
            "day_up",
            "A little extra",
            "You viewed files for {now}. That's {diff} more than usual.",
        ),
        (
            "day_usual",
            "day_usual",
            "About the same as usual",
            "You viewed files for {now}, like on most days.",
        ),
        (
            "day_easy",
            "day_easy",
            "An easy {weekday}",
            "You viewed files for {now}. Your usual is about {usual}.",
        ),
        (
            "day_quiet",
            "day_quiet",
            "A quiet {weekday}",
            "You viewed files for {now}, much less than usual.",
        ),
        (
            "big",
            "big",
            "A lot more viewing",
            "You viewed files for {now}. That's {times} as much as {before}.",
        ),
        ("up", "up", "Up from {before}", "You viewed files for {now}. That's {diff} more."),
        (
            "usual",
            "usual",
            "About the same",
            "You viewed files for {now}, about as much as {before}.",
        ),
        (
            "easy",
            "easy",
            "A lighter {noun}",
            "You viewed files for {now}. That's down from {usual} {before_when}.",
        ),
        (
            "quiet",
            "quiet",
            "A break after {before}",
            "You viewed files for {now}, much less than {before}.",
        ),
    ),
    "top_person": _kind(
        "top_person",
        ("mostly", "mostly", "Mostly {person_head}", "{person} was in {share} of what you viewed."),
        (
            "owned",
            "owned",
            "{person_head}'s {noun}",
            "You viewed {person} for {time}. That's {share} of your viewing.",
        ),
        (
            "long",
            "long",
            "{person_head}, on repeat",
            "You viewed {person} for {time}. That's about {films}.",
        ),
        ("you_and", "", "You and {person_head}", "You viewed {person} for {time} {when}."),
        ("front", "", "Front and center", "You viewed {person} the most, for {time}."),
    ),
    "top_five": _kind(
        "top_five",
        (
            "runaway",
            "runaway",
            "{first_head}, far ahead",
            "You viewed {first} for {t1}. {second} came next with {t2}.",
        ),
        ("close", "close", "A close race", "{first} came out ahead of {second} by {gap}."),
        (
            "spread",
            "spread",
            "No clear favorite",
            "You viewed {n} People for almost the same time.",
        ),
        ("front_row", "", "Your most viewed People", "You viewed {n} People for {total} in total."),
        ("top", "", "Your top {n}", "{first} came first with {t1}."),
    ),
    "top_site": _kind(
        "top_site",
        ("mostly", "mostly", "Mostly {site_head}", "{share} of your viewing came from {site}."),
        ("little", "little", "A little {site_head}", "{site} came first with {time} of viewing."),
        (
            "led",
            "",
            "{site_head} came first",
            "You viewed files from {site} for {share} of the {unit}.",
        ),
        ("of_the", "", "Your Site of the {unit}", "You viewed files from {site} for {time}."),
        ("on_top", "", "{site_head} on top", "You spent {time} on files from {site}."),
    ),
    "top_tag": _kind(
        "top_tag",
        ("all", "mostly", "Mostly {tag_head}", "{share} of what you viewed had the Tag {tag}."),
        (
            "dash",
            "little",
            "A little {tag_head}",
            "{tag} was your top Tag, with {time} of viewing.",
        ),
        (
            "kind_of",
            "",
            "A {tag_head} kind of {noun}",
            "You viewed files with the Tag {tag} for {time}.",
        ),
        (
            "above",
            "",
            "{tag_head}, above the rest",
            "You viewed {tag} for {time}. That's {share} of your {unit}.",
        ),
        ("tagged", "", "Your top Tag", "{tag} came first with {time} of viewing."),
    ),
    "top_song": _kind(
        "top_song",
        ("stuck", "long", "Stuck in your head", "{song} played in {time} of what you viewed."),
        ("for_the", "little", "A Song for the {unit}", "You viewed files with {song} for {time}."),
        ("soundtrack", "", "Your soundtrack: {song_head}", "You heard {song} for {time}."),
        ("song_of", "", "The Song of the {unit}", "{song} played for {time}."),
        ("scored", "", "Your top Song", "{song} came first with {time}."),
    ),
    "first_last": _kind(
        "first_last",
        (
            "early",
            "early",
            "An early start",
            "You opened your first file at {first_at}. The last was at {last_at}.",
        ),
        (
            "late",
            "late",
            "A late night",
            "You opened your last file at {last_at}. The first was at {first_at}.",
        ),
        (
            "both",
            "both",
            "An early start, late finish",
            "Your first file was at {first_at}. The last was at {last_at}.",
        ),
        (
            "long",
            "long",
            "A {span_hours}-hour day",
            "That's the time between your first file and your last.",
        ),
        ("short", "short", "Short and sweet", "Your first and last files were {gap} apart."),
        (
            "bookends",
            "",
            "Your first and last files",
            "You started with {first_file} and ended with {last_file}.",
        ),
        (
            "from_to",
            "",
            "{first_head} to {last_head}",
            "You opened your first and last files {gap} apart.",
        ),
    ),
    "when": _kind(
        "when",
        (
            "near",
            "day_near",
            "{hour} was your hour",
            "Your {part}s are usually busiest around {usual_bare}.",
        ),
        (
            "far",
            "day_far",
            "A different hour",
            "You viewed the most at {hour}. Your usual is around {usual_hour}.",
        ),
        (
            "same",
            "day_same",
            "Right on schedule",
            "You viewed the most at {hour}, the same as usual.",
        ),
        (
            "moved",
            "moved",
            "A new favorite hour",
            "You viewed the most at {hour}. For {before}, that was {usual_hour}.",
        ),
        ("late", "late", "After midnight", "Your busiest hour started at {hour}."),
        ("morning", "morning", "A morning person", "{hour} was your busiest hour {when}."),
        ("prime", "", "Your busiest hour: {hour}", "You did {share} of your viewing in that hour."),
        (
            "slot",
            "",
            "{weekday_head} at {hour}",
            "{weekday_share} of your viewing was on {weekday_plain}.",
        ),
    ),
    "theater": _kind(
        "theater",
        ("films", "films", "{time_head} in Theater", "That's about {films}."),
        ("night", "night", "Theater night", "You spent {time} in Theater. That's {films}."),
        ("encore", "more", "More time in Theater", "That's {diff} more than {than}."),
        (
            "double",
            "double",
            "Almost a double feature",
            "You spent {time} in Theater. Another {left} makes two films.",
        ),
        ("short", "short", "A short show", "You spent {time} in Theater {when}."),
        ("big_screen", "", "The big screen", "Theater played for {time} {when}."),
    ),
    "sift_did": _kind(
        "sift_did",
        (
            "day_quiet",
            "day_quiet",
            "{n} files imported",
            "A quiet day for your library. You usually import {usual} on a {weekday}.",
        ),
        (
            "quiet",
            "quiet",
            "{n} new files",
            "A quiet {unit} for your library. For {before}, that was {usual}.",
        ),
        ("big", "big", "A big import {unit}", "You imported {n} files. That's {times} {than}."),
        ("small", "small", "A small batch", "You imported {n} files."),
        ("huge", "huge", "Your library grew", "You imported {n} files {when}."),
        ("faces", "faces", "New names for faces", "You named {faces} faces {when}."),
        (
            "organized",
            "organized",
            "Your answers in Organize",
            "You answered {decided} questions {when}.",
        ),
        ("filed", "filed", "Organized files", "You organized {filed} files {when}."),
        ("ready", "", "New in your library", "You imported {n} new files {when}."),
    ),
    "rated": _kind(
        "rated",
        ("opinions", "", "You had opinions", "You rated {rated} {when}."),
        (
            "stars",
            "stars",
            "New in your Favorites",
            "You added {starred} to your Favorites {when}.",
        ),
        (
            "both",
            "both",
            "Rated and favorited",
            "You rated {rated} and added {starred_n} to your Favorites.",
        ),
        (
            "many",
            "many",
            "The critic is in",
            "You gave {rated_n} ratings {when}. That's {per_day} a day.",
        ),
        ("few", "few", "A careful eye", "You rated {rated}."),
    ),
    "o": _kind(
        "o",
        ("count", "", "Keeping count", "You had {presses} {when}."),
        ("moved", "", "The O counter moved", "You had {presses}."),
        ("one", "one", "One and done", "You pressed O once {when}."),
        ("many", "many", "{n} and counting", "That's {per_day} O presses a day {when}."),
        ("tally", "", "Your O count", "The O counter had {presses} {when}."),
    ),
    "closing": _kind(
        "closing",
        ("that_was", "", "That was {span}", "See you {next}."),
        ("same_time", "", "Same time {next}?", "Your next recap is on the way."),
        ("wrap", "", "And that's a wrap", "That's everything from {span}."),
        (
            "quite",
            "year_long",
            "Quite a year",
            "You viewed files for {total}. That's {days} without a break.",
        ),
        ("numbers", "year", "Your year in numbers", "Nobody else can see your recap."),
    ),
    "top_file": _kind(
        "top_file",
        (
            "repeat",
            "repeat",
            "On repeat",
            "You viewed one {kind_word} more than any other: {views}.",
        ),
        ("stuck", "stuck", "One you came back to", "You came back to {file} {more} more times."),
        ("twice", "twice", "Twice is nice", "You viewed your top file twice."),
        ("named", "", "Your file of the {unit}", "You viewed {file} {once}."),
        ("another", "", "Worth another look", "One {kind_word} had {views} {when}."),
    ),
    "new_favourite": _kind(
        "new_favourite",
        ("new", "", "A new favorite", "You viewed {file} {once} on the first day."),
        ("love", "", "Love at first view", "A new file had {views} on the first day."),
        ("classic", "", "Instant classic", "You found {file} and viewed the file {once}."),
        (
            "hooked",
            "hooked",
            "Hooked from the start",
            "A new file had {views} on the first day alone.",
        ),
        ("keeper", "", "A keeper", "You found {file} {when} and viewed the file {once}."),
    ),
    "rediscovered": _kind(
        "rediscovered",
        ("long_time", "", "Long time, no see", "You viewed {file} again after {days}."),
        ("welcome", "", "Welcome back", "You viewed {file} for the first time in {days}."),
        (
            "archive",
            "archive",
            "Back from the archive",
            "You last viewed {file} more than {years} ago.",
        ),
        ("dusted", "dusted", "Found again", "You last viewed {file} {months} ago."),
        ("still_good", "", "Still good", "You came back to {file} after {days}."),
    ),
    "session": _kind(
        "session",
        ("deep", "deep", "{pages_n} pages deep", "You spent {time} in Sift."),
        ("long", "long", "One long session", "You used Sift for {time} in one session."),
        ("short", "short", "Quick and to the point", "Your longest session was {time}."),
        ("open", "open", "A session that kept going", "You kept Sift open for {time}."),
        ("longest", "", "Your longest session", "You spent {time} in Sift and opened {pages}."),
    ),
    "downloads": _kind(
        "downloads",
        ("haul", "", "Your downloads", "Sift finished {downloads} {when}."),
        (
            "big",
            "big",
            "A lot of downloads",
            "Sift finished {n} downloads. That's {per_day} a day.",
        ),
        ("one", "one", "One for your library", "Sift finished 1 download {when}."),
        ("new", "", "Downloaded and ready", "You have {downloads} ready to view."),
        ("sites", "", "Freshly downloaded", "You downloaded {n} files from your Sites {when}."),
    ),
    "theater_files": _kind(
        "theater_files",
        ("wall", "", "Wall to wall", "Theater played {files}."),
        ("packed", "packed", "A packed wall", "Theater played {files}. That's {per_day} a day."),
        ("lineup", "", "Theater's lineup", "Theater played {files} {when}."),
        ("small", "small", "A short lineup", "You had {files} in Theater."),
        ("rounds", "rounds", "Round after round", "Theater showed you {files}."),
    ),
    "alongside": _kind(
        "alongside",
        ("in_step", "", "{a} and {b}, in step", "Both went up and down together over {n}."),
        ("pattern", "", "A pattern of yours", "On the {units} {a} went up, {b} went up too."),
        ("rising", "", "Rising together", "When {a} went up, {b} went up too."),
        ("as_one", "", "These two go together", "{a} and {b} changed together over {n}."),
        ("kind", "", "Two of a kind", "{a} and {b} followed one pattern over {n}."),
    ),
    "mosaic": _kind(
        "mosaic",
        ("top", "", "Your top {n} files", "The first had {v1}, and the next had {v2}."),
        ("runaway", "runaway", "One clear favorite", "Your top file had {v1}. The next had {v2}."),
        ("reel", "", "Your most viewed files", "These {n} had {total} in total."),
        ("rotation", "", "On heavy rotation", "Your top {n} files had {total}."),
        ("close", "close", "Neck and neck", "Your top two files had {v1} and {v2}."),
    ),
    "before_after": _kind(
        "before_after",
        (
            "focus",
            "changed",
            "A change of focus",
            "You viewed mostly {k1} in {m1} and {k2} in {m2}.",
        ),
        (
            "from_to",
            "changed",
            "From {k1} to {k2}",
            "That's how your viewing changed from {m1} to {m2}.",
        ),
        ("steady", "same", "No change", "You viewed mostly {k} in {m1} and in {m2}."),
        ("still", "same", "Still {k}", "You viewed mostly {k} in both {m1} and {m2}."),
        ("true", "same", "True to {k}", "You started and ended the year with mostly {k}."),
    ),
    "race": _kind(
        "race",
        (
            "every",
            "every",
            "{person_head}, every month",
            "You viewed {person} the most in all {of} months.",
        ),
        ("most", "most", "{person_head}'s year", "{person} came first in {m} of {of} months."),
        (
            "varied",
            "varied",
            "The lead kept changing",
            "{leaders} different People came first in a month.",
        ),
        ("race", "", "The race for the top", "{person} led {m} of {of_months}."),
        ("monthly", "", "Month by month", "{person} came first in {m_months}."),
    ),
    "heatmap": _kind(
        "heatmap",
        ("days", "", "{days}", "You viewed files on {share} of days {when}."),
        ("brightest", "", "Your busiest day", "You viewed files for {busiest_time} on {busiest}."),
        (
            "streak",
            "streak",
            "{streak} in a row",
            "You viewed files every day from {streak_from} to {streak_to}.",
        ),
        (
            "shape",
            "shape",
            "Your year, day by day",
            "{best_month} was your busiest month, and {quiet_month} your quietest.",
        ),
        (
            "column",
            "column",
            "{weekday}s came first",
            "Your busiest weekday had {weekday_share} of your viewing.",
        ),
    ),
}
