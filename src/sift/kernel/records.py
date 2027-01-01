# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.records_found import FoundRecord, SourceAnswer, SourceLink
from sift.kernel.records_registry import (
    CONSTANT,
    LIST_KINDS,
    SPELLED,
    Field,
    FieldError,
    Group,
    Kind,
    Shown,
    Subject,
    every_field,
    field,
    fields_filled,
    fields_of,
    register_field,
    said_plainly,
    value_said,
)

__all__ = [
    "CONSTANT",
    "LIST_KINDS",
    "SPELLED",
    "Field",
    "FieldError",
    "FoundRecord",
    "Group",
    "Kind",
    "Shown",
    "SourceAnswer",
    "SourceLink",
    "Subject",
    "every_field",
    "field",
    "fields_filled",
    "fields_of",
    "register_field",
    "said_plainly",
    "value_said",
]


def _person() -> None:
    _person_named()
    _person_tagged()
    _person_described()
    _person_looks()


def _person_named() -> None:
    register_field(
        key="name",
        subject=Subject.PERSON,
        label="Name",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="aliases",
        subject=Subject.PERSON,
        label="Aliases",
        kind=Kind.NAMES,
        editable=True,
        suggests="people",
        entry="another name",
        help="Other names this Person uses. Searching for an alias also finds this Person.",
    )
    register_field(
        key="details",
        subject=Subject.PERSON,
        label="Details",
        kind=Kind.PARAGRAPH,
        admins_only=True,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="links",
        subject=Subject.PERSON,
        label="Links",
        kind=Kind.LINKS,
        editable=True,
        entry="https://\u2026",
        help="Links to this Person online.",
    )
    register_field(
        key="accounts",
        subject=Subject.PERSON,
        label="Usernames",
        kind=Kind.ACCOUNTS,
        editable=False,
        imported=True,
        help=(
            "This Person's usernames on each Site. Files from a username also count as files"
            " of this Person."
        ),
    )


def _person_tagged() -> None:
    register_field(
        key="tags",
        subject=Subject.PERSON,
        label="Tags",
        kind=Kind.TAGS,
        shown=Shown.MORE,
        editable=True,
        faceted=True,
    )
    register_field(
        key="pmv_creator",
        subject=Subject.PERSON,
        label="Is PMV creator",
        kind=Kind.FLAG,
        shown=Shown.MORE,
        editable=True,
        imported=False,
        faceted=True,
        help=(
            "Sift selects this for you when a stash-box lists a PMV creator as a person. You"
            " can also select it yourself."
        ),
    )


def _person_described() -> None:
    register_field(
        key="birth_date",
        subject=Subject.PERSON,
        label="Birthdate",
        kind=Kind.DATE,
        editable=True,
    )
    register_field(
        key="country",
        subject=Subject.PERSON,
        label="Nationality",
        kind=Kind.COUNTRY,
        editable=True,
        help="Sift stores this as a two-letter country code.",
        faceted=True,
    )
    register_field(
        key="hair_color",
        subject=Subject.PERSON,
        label="Hair color",
        kind=Kind.WORD,
        editable=True,
        faceted=True,
    )
    register_field(
        key="age",
        subject=Subject.PERSON,
        label="Age",
        kind=Kind.COUNT,
        help="Sift calculates this from the birthdate.",
        faceted=True,
    )
    register_field(
        key="measurements",
        subject=Subject.PERSON,
        label="Measurements",
        kind=Kind.TEXT,
        editable=True,
        help="Bust, waist and hips, for example 34B-27-37.",
    )
    register_field(
        key="disambiguation",
        subject=Subject.PERSON,
        label="Disambiguation",
        kind=Kind.TEXT,
        shown=Shown.EVERY,
        editable=True,
        help="Something that distinguishes this Person from others with the same name.",
    )
    register_field(
        key="gender",
        subject=Subject.PERSON,
        label="Gender",
        kind=Kind.WORD,
        shown=Shown.EVERY,
        editable=True,
        faceted=True,
    )


def _person_looks() -> None:
    register_field(
        key="ethnicity",
        subject=Subject.PERSON,
        label="Ethnicity",
        kind=Kind.WORD,
        shown=Shown.EVERY,
        editable=True,
        faceted=True,
    )
    register_field(
        key="eye_color",
        subject=Subject.PERSON,
        label="Eye color",
        kind=Kind.WORD,
        shown=Shown.EVERY,
        editable=True,
        faceted=True,
    )
    register_field(
        key="height_cm",
        subject=Subject.PERSON,
        label="Height",
        kind=Kind.LENGTH,
        shown=Shown.EVERY,
        editable=True,
        faceted=True,
    )
    register_field(
        key="breast_type",
        subject=Subject.PERSON,
        label="Breast type",
        kind=Kind.WORD,
        shown=Shown.EVERY,
        editable=True,
        faceted=True,
    )
    register_field(
        key="career_start_year",
        subject=Subject.PERSON,
        label="Career start",
        kind=Kind.YEAR,
        shown=Shown.EVERY,
        editable=True,
        faceted=True,
    )
    register_field(
        key="career_end_year",
        subject=Subject.PERSON,
        label="Career end",
        kind=Kind.YEAR,
        shown=Shown.EVERY,
        editable=True,
    )
    register_field(
        key="tattoos",
        subject=Subject.PERSON,
        label="Tattoos",
        kind=Kind.NAMES,
        shown=Shown.EVERY,
        editable=True,
        entry="a tattoo",
        help="One per line.",
    )
    register_field(
        key="piercings",
        subject=Subject.PERSON,
        label="Piercings",
        kind=Kind.NAMES,
        shown=Shown.EVERY,
        editable=True,
        entry="a piercing",
        help="One per line.",
    )


def _site() -> None:
    register_field(
        key="name",
        subject=Subject.SITE,
        label="Name",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="links",
        subject=Subject.SITE,
        label="Links",
        kind=Kind.LINKS,
        editable=True,
        entry="https://\u2026",
        help="The Site's web address.",
    )
    register_field(
        key="details",
        subject=Subject.SITE,
        label="Details",
        kind=Kind.PARAGRAPH,
        admins_only=True,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="tags",
        subject=Subject.SITE,
        label="Tags",
        kind=Kind.TAGS,
        shown=Shown.MORE,
        editable=True,
        faceted=True,
    )
    register_field(
        key="aliases",
        subject=Subject.SITE,
        label="Aliases",
        kind=Kind.NAMES,
        editable=True,
        entry="another name",
        suggests="sites",
        help="Other names for this Site. Searching for an alias also finds this Site.",
    )
    register_field(
        key="parent",
        subject=Subject.SITE,
        label="Part of",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
        suggests="sites",
        links_to="site",
        help="The network or larger Site this one belongs to.",
        faceted=True,
    )


def _tag() -> None:
    register_field(
        key="name",
        subject=Subject.TAG,
        label="Name",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
        imported=False,
    )
    register_field(
        key="aliases",
        subject=Subject.TAG,
        label="Aliases",
        kind=Kind.NAMES,
        editable=True,
        suggests="tags",
        entry="another word",
        help="Other names for this Tag. Searching for an alias also finds this Tag.",
    )
    register_field(
        key="parent",
        subject=Subject.TAG,
        label="Part of",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
        imported=False,
        suggests="tags",
        links_to="tag",
        help=(
            "The broader Tag this one belongs to. Filtering by the broader Tag also finds"
            " files with this one."
        ),
        faceted=True,
    )
    register_field(
        key="category",
        subject=Subject.TAG,
        label="Category",
        kind=Kind.WORD,
        editable=True,
        faceted=True,
    )
    register_field(
        key="description",
        subject=Subject.TAG,
        label="Description",
        kind=Kind.PARAGRAPH,
        admins_only=True,
        shown=Shown.MORE,
        editable=True,
        help="What this Tag means, so everyone uses it the same way.",
    )


def _photo_set() -> None:
    register_field(
        key="name",
        subject=Subject.PHOTO_SET,
        label="Name",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="details",
        subject=Subject.PHOTO_SET,
        label="Details",
        kind=Kind.PARAGRAPH,
        admins_only=True,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="origin_url",
        subject=Subject.PHOTO_SET,
        label="Downloaded from",
        kind=Kind.LINKS,
        help="The page Sift downloaded this from. This is empty if the files came from a folder.",
    )


def _song() -> None:
    register_field(
        key="name",
        subject=Subject.SONG,
        label="Name",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="details",
        subject=Subject.SONG,
        label="Details",
        kind=Kind.PARAGRAPH,
        admins_only=True,
        shown=Shown.MORE,
        editable=True,
    )
    register_field(
        key="artists",
        subject=Subject.SONG,
        label="Artists",
        kind=Kind.NAMES,
        shown=Shown.MORE,
        editable=True,
        imported=False,
        entry="an artist",
        ordered=True,
        faceted=True,
    )


def _asset() -> None:
    _asset_written()
    _asset_named()
    _asset_measured()
    _asset_drawn_above()
    _asset_bit_depth()


def _asset_written() -> None:
    register_field(
        key="title",
        subject=Subject.ASSET,
        label="Title",
        kind=Kind.TEXT,
        editable=True,
        help="The file's title, which can be different from its filename.",
    )
    register_field(
        key="download_url",
        subject=Subject.ASSET,
        label="Downloaded from",
        kind=Kind.LINK,
        editable=True,
        imported=False,
        help=(
            "The page Sift downloaded this from. This is empty if you didn't download it with Sift."
        ),
    )
    register_field(
        key="release_date",
        subject=Subject.ASSET,
        label="Released",
        kind=Kind.DATE,
        editable=True,
        help="The date this was released, not the date you imported it.",
        faceted=True,
    )
    register_field(
        key="details",
        subject=Subject.ASSET,
        label="Details",
        kind=Kind.PARAGRAPH,
        admins_only=True,
        editable=True,
        help="A description from whoever released this.",
    )
    register_field(
        key="links",
        subject=Subject.ASSET,
        label="Links",
        kind=Kind.LINKS,
        editable=True,
        entry="https://\u2026",
        help="Links to this release online.",
    )
    register_field(
        key="production_date",
        subject=Subject.ASSET,
        label="Shot on",
        kind=Kind.DATE,
        shown=Shown.EVERY,
        editable=True,
        help="The date this was filmed, which is usually before its release date.",
        faceted=False,
    )
    register_field(
        key="site_code",
        subject=Subject.ASSET,
        label="Site code",
        kind=Kind.TEXT,
        shown=Shown.EVERY,
        editable=True,
        help="The code or ID the Site uses for this release.",
    )


def _asset_named() -> None:
    register_field(
        key="music",
        subject=Subject.ASSET,
        label="Music",
        kind=Kind.TEXT,
        editable=True,
        help="The Song in this file, as listed on its Site.",
    )
    register_field(
        key="filename",
        subject=Subject.ASSET,
        label="Filename",
        kind=Kind.FILENAME,
        editable=True,
        imported=False,
        help="The filename on disk. Changing this renames the file.",
    )


def _asset_measured() -> None:
    register_field(
        key="where",
        subject=Subject.ASSET,
        label="File location",
        kind=Kind.PATH,
        group=Group.MEDIA,
    )
    register_field(
        key="added_at",
        subject=Subject.ASSET,
        label="Added",
        kind=Kind.TIMESTAMP,
        group=Group.MEDIA,
    )
    register_field(
        key="duration_ms",
        subject=Subject.ASSET,
        label="Length",
        kind=Kind.DURATION,
        group=Group.MEDIA,
    )
    register_field(
        key="dimensions",
        subject=Subject.ASSET,
        label="Dimensions",
        kind=Kind.DIMENSIONS,
        group=Group.MEDIA,
    )
    register_field(
        key="size_bytes",
        subject=Subject.ASSET,
        label="Size",
        kind=Kind.BYTES,
        group=Group.MEDIA,
    )
    register_field(
        key="container",
        subject=Subject.ASSET,
        label="Container",
        kind=Kind.WORD,
        group=Group.MEDIA,
    )
    register_field(
        key="vcodec",
        subject=Subject.ASSET,
        label="Video codec",
        kind=Kind.CODEC,
        group=Group.MEDIA,
    )
    register_field(
        key="acodec",
        subject=Subject.ASSET,
        label="Audio codec",
        kind=Kind.CODEC,
        group=Group.MEDIA,
    )
    register_field(
        key="fps",
        subject=Subject.ASSET,
        label="Frame rate",
        kind=Kind.RATE,
        group=Group.MEDIA,
    )


def _asset_drawn_above() -> None:
    register_field(
        key="people",
        subject=Subject.ASSET,
        label="The People in this file",
        kind=Kind.NAMES,
        shown=Shown.ELSEWHERE,
        imported=True,
        help="The People a stash-box lists in this file.",
    )
    register_field(
        key="tags",
        subject=Subject.ASSET,
        label="Tags",
        kind=Kind.NAMES,
        shown=Shown.ELSEWHERE,
        imported=True,
        help="The title a stash-box lists for this file.",
    )
    register_field(
        key="site",
        subject=Subject.ASSET,
        label="Site",
        kind=Kind.TEXT,
        shown=Shown.ELSEWHERE,
        imported=True,
        help="The Site a stash-box lists for this file.",
    )
    register_field(
        key="accounts",
        subject=Subject.ASSET,
        label="Usernames",
        kind=Kind.ACCOUNTS,
        shown=Shown.ELSEWHERE,
        imported=True,
        help="The username a stash-box lists for this file.",
    )
    register_field(
        key="creator",
        subject=Subject.ASSET,
        label="Who made it",
        kind=Kind.TEXT,
        shown=Shown.ELSEWHERE,
        imported=True,
        help="The creator a stash-box lists for this file, if it lists creators as people.",
    )


def _asset_bit_depth() -> None:
    register_field(
        key="bit_depth",
        subject=Subject.ASSET,
        label="Bit depth",
        kind=Kind.DEPTH,
        shown=Shown.MORE,
        group=Group.MEDIA,
    )


def _account() -> None:
    register_field(
        key="display_name",
        subject=Subject.USERNAME,
        label="Shown as",
        kind=Kind.TEXT,
        editable=True,
        help="The display name on the Site, if it's different from the username.",
    )
    register_field(
        key="links",
        subject=Subject.USERNAME,
        label="Links",
        kind=Kind.LINKS,
        editable=True,
        entry="https://\u2026",
        help="The link to this username's page on the Site.",
    )
    register_field(
        key="number",
        subject=Subject.USERNAME,
        label="User ID on the Site",
        kind=Kind.TEXT,
        shown=Shown.MORE,
        editable=True,
        help=(
            "The permanent ID the Site gives this username. It stays the same if the username"
            " changes, so Sift uses it to match files."
        ),
    )


def _sources() -> None:
    for subject in (Subject.PERSON, Subject.SITE, Subject.TAG):
        register_field(
            key="sources",
            subject=subject,
            label="Stash-boxes",
            kind=Kind.SOURCES,
            shown=Shown.EVERY,
            help="Where these details came from, and when Sift last looked them up.",
        )


_person()

_site()

_tag()

_account()

_sources()

_photo_set()

_song()

_asset()
