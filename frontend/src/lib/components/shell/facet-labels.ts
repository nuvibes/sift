/* Screen words for filter values where the query language's word is not one to read; shared
 * by the panel and the bar's chips, and following preferences without a reload. */

import { SvelteMap } from 'svelte/reactivity';
import type { ReadonlyURLSearchParams } from '$app/state';
import type { ApiPath } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { appearance } from '$lib/theme/appearance.svelte';
import { countryName } from '$lib/people/countries';
import { heightBand } from '$lib/shell/measure';
import { calendarDay } from '$lib/shell/when';
import { ratingScale } from '$lib/library/rating.svelte';
import type { IconName } from '$lib/design/icons';
import type { EntityKind } from '$lib/entity/related.svelte';
import { BY_SUBJECT, type Facet, type Subject } from './filter-types';

// Stash-boxes Sift has a word for, by the server's slug, spelled as each spells itself.
const BOX_NAMES: Record<string, string> = {
	stashdb: 'StashDB',
	pmvstash: 'PMVStash',
	fansdb: 'FansDB'
};

/** A box as a row of the Enriched by column; `EnrichmentMarks` says the same sentence. */
export function boxRowLabel(name: string): string {
	return `Stash-box: ${name}`;
}

const BOX_ROWS: Record<string, string> = Object.fromEntries(
	Object.entries(BOX_NAMES).map(([slug, name]) => [slug, boxRowLabel(name)])
);

const LABELS: Record<string, Record<string, string>> = {
	// The screen's words for the three kinds; the value stays the language's (`media:gif`).
	media: { image: 'Photos', video: 'Videos', gif: 'GIFs' },
	// Every state is spelled out, since a value also comes from a typed address.
	viewed: {
		yes: 'Viewed',
		/* `yes` stays the wide word, which Recently viewed is built on. */
		done: 'Viewed',
		none: 'Not viewed',
		finished: 'Done',
		started: 'In progress',
		/* Said as the act, since it is the list the Continue watching wall is made of. */
		continue: 'Continue watching'
	},
	// The tile's own two words, capitalised as on its badge.
	sharing: {
		shared: 'Shared',
		restricted: 'Restricted',
		none: 'Not shared',
		any: 'Shared or restricted'
	},
	/* Beside the stars (`ratingScale.said`). */
	rating: { none: 'Not rated', any: 'Rated' },
	orientation: { landscape: 'Landscape', portrait: 'Portrait', square: 'Square' },
	// Whole facts on the rows, as `viewed` says them, because "yes" under a heading is read twice.
	fav: { yes: 'Favorite', no: 'Not a favorite' },
	loops: { any: 'Has Loops', none: 'No Loops' },
	// Said whole, for the reason the Loops row above is.
	songs: { any: 'Has a Song', none: 'No Song' },
	tags: { any: 'Has Tags', none: 'No Tags' },
	people: { any: 'Has people', none: 'No people' },
	sites: { any: 'Has a Site', none: 'No Site' },
	collections: { any: 'In a Collection', none: 'In no Collection' },
	photo_sets: { any: 'In a Photo Set', none: 'In no Photo Set' },
	// What Sift could not make for a file, in the words the rest of Sift names each product by.
	left_out: {
		thumbnails: 'Thumbnails',
		previews: 'Hover previews',
		sprites: 'Scrubber strips',
		fingerprints: 'Fingerprints',
		faces: 'Faces',
		meaning: 'Smart Search',
		watermarks: 'Watermarks'
	},
	// `stash` is the union of the box rows; its word stays for a chip built from an address.
	enriched: {
		stash: 'A stash-box',
		faces: 'Sift, from a face',
		folder: 'Sift, from a folder name',
		/* Sift read the file's own name, which told it the Site, never who is in it. */
		filename: 'Sift, from a filename',
		/* Its own row: a name and a mark often disagree. */
		watermark: 'Sift, from a watermark',
		/* A file-name inference confirmed by two fields inside the file; worth checking. */
		metadata: 'Sift, from file metadata',
		/* AcoustID's name first, as a stash-box's row, because AcoustID said it and Sift asked. */
		acoustid: 'AcoustID, from the music',
		/* Never values of this facet: words for the Created by line (`madeBySaid`). */
		download: 'Sift, from a download',
		/* A row (a file, a person, a Site, a Username) that arrived from another install. */
		swap: 'Sift, from a Swap',
		/* A file Sift added from a library folder, as its History says (see `FILE_MAKERS`). */
		library: 'Sift, from a library folder',
		mirror: 'Sift, from a folder named after a username',
		produced: 'Sift, while creating a copy',
		archive: 'Sift, from a .zip file',
		/* Retired: a Photo Set Sift created from a proposed shoot carries it still. */
		shoot: 'Sift: from a shoot',
		/* A song made from what AcoustID answered; never a value of the facet. */
		music_lookup: 'Sift, from AcoustID',
		/* A person made from a facial fingerprints file or a folder of pictures; never a value. */
		facial_fingerprints: 'Sift, from facial fingerprints',
		/* What a Stash library imported: the library's own record, copied, so not `stash`. */
		stash_library: 'Sift, from a Stash library',
		/* Imported whole and attached to no file there, listed apart for one look over them. */
		stash_unattached: 'Sift, from a Stash library without any files',
		/* Entity walls count `none` too: both halves are worth looking at. */
		none: 'Not enriched',
		...BOX_ROWS
	},
	/** Who made the row; rows older than the column carry no word. */
	created: {
		sift: 'Sift',
		me: 'You',
		/* Reviewing these is the reason to open this column after bringing Stash in. */
		stash_unattached: 'From Stash, without any files',
		...BOX_NAMES
	},
	/** How recently a box answered, apart from who wrote; "Kept local" is the one decision. */
	enrichment: {
		local: 'Kept local',
		never: 'Never asked',
		today: 'Asked today',
		week: 'Asked this week',
		month: 'Asked this month',
		older: 'Asked longer ago'
	},
	/** Presence facets on entity walls, said whole; `linked` is retired (`LINKED_FACET`). */
	linked: { yes: 'Enriched by a stash-box', no: 'Not enriched' },
	cover: { yes: 'Has a cover photo', no: 'No cover photo' },
	/* "None" because the column's heading carries the whole phrase. */
	disagrees: { yes: 'Has disagreements', no: 'None' },
	/* Who MAKES the edits. Both spellings: `pmv_creator` is the record's key, `pmv` is typed. */
	pmv_creator: { yes: 'PMV creator', no: 'Not a PMV creator' },
	pmv: { yes: 'PMV creator', no: 'Not a PMV creator' },
	usernames: { yes: 'Has usernames', no: 'No usernames' },
	// A shelf somebody else made is here because it was SHARED, which is the fact worth reading.
	// A guest's own collections are counted for an admin only, and listed only on picking them.
	mine: { yes: 'Yours', no: 'Shared with you', guests: "Guests' Collections" }
};

// A stash-box's enum words (`BLONDE`), title-cased only per facet: a tag is a chosen name.
const TITLE_CASED = new Set([
	'gender',
	'hair',
	'hair_color',
	'eyes',
	'eye_color',
	'ethnicity',
	'breasts',
	'breast_type',
	'category'
]);

// Named by `$lib/people/countries`, so a facet value and a person's record read alike.
const NAMED_COUNTRIES = new Set(['nationality', 'country']);

/** Height bands under either spelling; stored in centimetres, read in the account's units. */
const HEIGHT_BANDS = new Set(['height', 'height_cm']);

/** One enum word as a phrase. `BREAST_AUGMENTED` is two words to read and one word to store. */
function titleCased(word: string): string {
	return word
		.toLowerCase()
		.split(/[\s_]+/)
		.filter(Boolean)
		.map((part) => part.charAt(0).toUpperCase() + part.slice(1))
		.join(' ');
}

// Names the server sent for ids, so a chip drawn from the address reads a name; bounded.
const NAMED_BY_THE_SERVER = new SvelteMap<string, string>();
const REMEMBER_AT_MOST = 2000;

function nameKey(facet: string, value: string): string {
	/* A space, which no facet KEY contains, so the first one is always the join. */
	return `${facet} ${value}`;
}

/** Whether a name for this value has been kept, so the bar knows whether to ask for one. */
export function facetNameKnown(facet: string, value: string): boolean {
	return NAMED_BY_THE_SERVER.has(nameKey(facet, value));
}

/** Keep the names one column answered with, for whatever draws those values elsewhere. */
export function rememberFacetNames(facet: string, values: readonly FacetValue[]): void {
	for (const one of values) {
		if (!one.label) continue;
		const key = nameKey(facet, one.value);
		NAMED_BY_THE_SERVER.delete(key);
		NAMED_BY_THE_SERVER.set(key, one.label);
	}
	while (NAMED_BY_THE_SERVER.size > REMEMBER_AT_MOST) {
		const oldest = NAMED_BY_THE_SERVER.keys().next().value;
		if (oldest === undefined) break;
		NAMED_BY_THE_SERVER.delete(oldest);
	}
}

// Only the author columns wear a glyph per value; each box Sift knows has its own.
const BOX_ICONS: Record<string, IconName> = {
	stashdb: 'inventory_2',
	pmvstash: 'movie',
	fansdb: 'person_celebrate'
};

const VALUE_ICONS: Record<string, Record<string, IconName>> = {
	enriched: {
		stash: 'inventory_2',
		faces: 'familiar_face_and_zone',
		facial_fingerprints: 'familiar_face_and_zone',
		folder: 'folder_supervised',
		filename: 'document_scanner',
		watermark: 'position_bottom_right',
		/* What a file SAYS about itself: the record panes' glyph. */
		metadata: 'quick_reference',
		/* A piece of music: the glyph the Music section and page wear. */
		acoustid: 'music_note_2',
		music_lookup: 'music_note_2',
		/* The passes the facet never shows, for the Created by line (see the labels above). */
		download: 'download',
		swap: 'swap_horiz',
		library: 'folder',
		mirror: 'content_copy',
		produced: 'auto_fix_high',
		archive: 'inbox',
		shoot: 'photo_library',
		...BOX_ICONS
	},
	/* Not the `enriched:` glyphs: that column names which pass, this one only that a pass ran. */
	created: {
		sift: 'auto_awesome',
		me: 'account_circle',
		/* A broken chain: on nothing, which is what the row is for. */
		stash_unattached: 'link_off',
		...BOX_ICONS
	}
};

/** The columns whose values wear a glyph each. Read by the test that keeps it to authors. */
export const VALUE_GLYPH_FACETS: readonly string[] = Object.keys(VALUE_ICONS);

/** The glyph for one value of one dimension, or nothing where the word carries it. */
export function facetValueIcon(facet: string, value: string): IconName | undefined {
	const made = facet === 'created' ? FILE_MAKERS[value] : undefined;
	if (made) return madeIcon(made.via, made.act);
	if (facet === 'created' && SIFT_MADE_BY.has(value)) return madeIcon(value);
	return VALUE_ICONS[facet]?.[value];
}

// The ways Sift made a person, Site or tag: one row per task, in its page's own words.
const SIFT_MADE_BY: ReadonlySet<string> = new Set([
	'folder',
	'filename',
	'metadata',
	'watermark',
	'mirror',
	'faces',
	'stash',
	'produced',
	'archive',
	'shoot',
	'stash_library',
	'music_lookup',
	'facial_fingerprints'
]);
const SIFT_FROM_A_STASH_BOX_ANSWER = 'Sift, from a stash-box';

// Who made a file, in the words and glyphs of the line that names makers (`madeLabel`).
const FILE_MAKERS: Readonly<Record<string, { readonly via: string; readonly act?: string }>> = {
	compress: { via: 'produced', act: 'compress' },
	edit: { via: 'produced', act: 'edit' },
	swap: { via: 'swap' },
	download: { via: 'download' },
	library: { via: 'library' }
};

// Which act a `produced` row came from; `facet-labels.test.ts` holds each glyph to its verb.
export const MADE_ACTS: Readonly<
	Record<string, { readonly icon: IconName; readonly label: string }>
> = {
	compress: { icon: 'compress', label: 'Sift, while compressing files' },
	edit: { icon: 'design_services', label: 'Sift, while editing files' }
};

/** The glyph for the pass that made a row, the act's own where the act is stored. */
export function madeIcon(via: string, act?: string | null): IconName | undefined {
	return (
		(via === 'produced' && act ? MADE_ACTS[act]?.icon : undefined) ??
		facetValueIcon('enriched', via)
	);
}

/** The Enriched by column's row for the pass that made a row, the act's own where it is stored. */
export function madeLabel(via: string, act?: string | null): string {
	return (
		(via === 'produced' && act ? MADE_ACTS[act]?.label : undefined) ??
		facetValueLabel('enriched', via)
	);
}

/** One stash-box's own glyph, by slug, or nothing for a box Sift has no word for. */
export function boxIcon(box: string | null | undefined): IconName | undefined {
	return box ? BOX_ICONS[box] : undefined;
}

/** A row after a preposition: a leading article is lowercased ("Created by a stash-box"). */
export function afterWords(row: string): string {
	return row.replace(/^(An?|The) /, (article) => article.toLowerCase());
}

/** The readable name for a value, narrowest rule first, else the value untouched. */
export function facetValueLabel(facet: string, value: string): string {
	const made = facet === 'created' ? FILE_MAKERS[value] : undefined;
	if (made) return madeLabel(made.via, made.act);
	if (facet === 'created' && SIFT_MADE_BY.has(value))
		return value === 'stash' ? SIFT_FROM_A_STASH_BOX_ANSWER : madeLabel(value);
	const said = LABELS[facet]?.[value];
	if (said !== undefined) return said;
	if (facet === 'rating') return ratingScale.said(value);
	if (facet === 'o_count') return oCountLabel(value);
	if (facet === 'duration') return durationBandLabel(value);
	if (facet === 'size') return sizeBandLabel(value);
	if (facet === 'added') return addedLabel(value);
	const named = NAMED_BY_THE_SERVER.get(nameKey(facet, value));
	if (named !== undefined) return named;
	if (NAMED_COUNTRIES.has(facet)) return countryName(value);
	/* The words are `$lib/shell/measure`'s, so the column and the record agree. */
	if (HEIGHT_BANDS.has(facet)) return heightBand(value, appearance.units);
	if (TITLE_CASED.has(facet)) return titleCased(value);
	return value;
}

/* A calendar day as `added:` writes one; a span counted back from today is no day. */
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** An `added:` span of calendar days as said: one day, a range, from a day, or until one. */
function addedLabel(value: string): string {
	const [from = '', to = '', ...rest] = value.split('..');
	if (rest.length > 0 || !value.includes('..')) return value;
	if (![from, to].every((end) => end === '' || DAY.test(end)) || (!from && !to)) return value;
	if (from && to) {
		return from === to ? calendarDay(from) : `${calendarDay(from)} to ${calendarDay(to)}`;
	}
	return from ? `from ${calendarDay(from)}` : `until ${calendarDay(to)}`;
}

// "Never" for nought; an older cut's ranges still come from kept links.
const O_COUNT_RANGES: Record<string, string> = {
	'2..4': '2 to 4 times',
	'5..9': '5 to 9 times',
	'10+': '10 or more times'
};

function oCountLabel(value: string): string {
	if (value === '0') return 'Never';
	if (value === '1') return 'Once';
	if (/^\d+$/.test(value)) return `${value} times`;
	return O_COUNT_RANGES[value] ?? value;
}

// Duration bands as words; a gate holds this table to the server's `duration` column.
const DURATION_BANDS: Record<string, string> = {
	'0s..<1m': 'Under 1 minute',
	'1m..<3m': '1 to 3 minutes',
	'3m..<5m': '3 to 5 minutes',
	'5m..<15m': '5 to 15 minutes',
	'15m..<30m': '15 to 30 minutes',
	'30m..<60m': '30 to 60 minutes',
	'60m+': '60 minutes or more'
};

/* An older cut, still in kept links; `bandOrder` reads only the table above. */
const DURATION_BEFORE: Record<string, string> = {
	'0s..<30s': 'Under 30 seconds',
	'30s..<60s': '30 seconds to 1 minute',
	'60s..<3m': '1 to 3 minutes',
	'5m..<10m': '5 to 10 minutes',
	'10m..<20m': '10 to 20 minutes',
	'20m+': 'Over 20 minutes'
};

function durationBandLabel(value: string): string {
	return DURATION_BANDS[value] ?? DURATION_BEFORE[value] ?? value;
}

// MB and GB as `size:` counts them, in thousands: the unit typed is the unit the row shows.
const SIZE_BANDS: Record<string, string> = {
	'0..<1mb': 'Under 1 MB',
	'1mb..<10mb': '1 to 10 MB',
	'10mb..<100mb': '10 to 100 MB',
	'100mb..<1gb': '100 MB to 1 GB',
	'1gb..<5gb': '1 to 5 GB',
	'5gb+': '5 GB or more'
};

/* An older cut of the column, for a chip built from a filter kept under one. */
const SIZE_BEFORE: Record<string, string> = {
	'0..<10mb': 'Under 10 MB',
	'1gb+': 'Over 1 GB'
};

function sizeBandLabel(value: string): string {
	return SIZE_BANDS[value] ?? SIZE_BEFORE[value] ?? value;
}

/** The Rating column's rows on the scale drawn: not rated, then the best first. */
function ratingRows(): string[] {
	const best = Array.from({ length: ratingScale.stars }, (_, at) => ratingScale.stars - at);
	return ['none', ...best.map((star) => ratingScale.range(star))];
}

/**
 * A column's rows as they are drawn. The server counts each rating out of ten, and at five stars
 * two of them are one star: one row, its count their sum, its value the range that asks for both.
 */
export function drawnRows(facet: string, rows: FacetValue[]): FacetValue[] {
	if (facet !== 'rating') return rows;
	const drawn = new Map<string, FacetValue>();
	for (const row of rows) {
		const star = ratingScale.shown(Number(row.value));
		const value = star !== null && Number.isInteger(star) ? ratingScale.range(star) : row.value;
		const held = drawn.get(value);
		drawn.set(value, { ...row, value, count: row.count + (held?.count ?? 0) });
	}
	return [...drawn.values()];
}

const RATING_RANGE = /^(-?)(\d+)\.\.(\d+)$/;

/** One filter's values as its wall's route reads them: a range of ratings only a wall of files
 * reads, so a wall of things is asked for each rating in it. */
export function asSent(subject: Subject, facet: string, values: string[]): string[] {
	if (subject === 'asset' || facet !== 'rating') return values;
	return values.flatMap((value) => {
		const [, sign, low, high] = RATING_RANGE.exec(value) ?? [];
		if (low === undefined || high === undefined) return [value];
		const from = Number(low);
		return Array.from(
			{ length: Math.min(Number(high), 10) - from + 1 },
			(_, at) => `${sign}${from + at}`
		);
	});
}

/** A ladder's values in the order they are read, or null for a list, not a ladder. */
export function bandOrder(facet: string): readonly string[] | null {
	if (facet === 'duration') return Object.keys(DURATION_BANDS);
	if (facet === 'size') return Object.keys(SIZE_BANDS);
	if (facet === 'rating') return ratingRows();
	return null;
}

// Columns of whole numbers (an age, an O count), listed ascending like a ladder.
const COUNTED_UP: ReadonlySet<string> = new Set(['age', 'o_count']);

/** Whether a column's rows are numbers to list in ascending order. See `COUNTED_UP`. */
export function countsUp(facet: string): boolean {
	return COUNTED_UP.has(facet);
}

export type { Facet, Subject } from './filter-types';

/** Every COLUMN this noun has, in the fixed order its panel draws them, without the retired. */
export function facetsFor(subject: Subject): readonly Facet[] {
	return BY_SUBJECT[subject].filter((one) => !one.retired);
}

export function facetNames(subject: Subject, key: string): 'site' | 'tag' | undefined {
	return BY_SUBJECT[subject].find((one) => one.key === key)?.names;
}

/** Just the keys, retired ones in, so a saved link does not widen to the whole wall. */
export function facetKeys(subject: Subject): readonly string[] {
	return BY_SUBJECT[subject].map((one) => one.key);
}

/* Where a noun's counts come from: each list route, under the filtering the wall is paged with. */
export function facetRoute(subject: Subject): ApiPath {
	if (subject === 'asset') return '/assets/facets';
	if (subject === 'person') return '/people/facets';
	if (subject === 'site') return '/sites/facets';
	if (subject === 'tag') return '/tags/facets';
	if (subject === 'collection') return '/collections/facets';
	if (subject === 'download') return '/downloads/facets';
	if (subject === 'song') return '/songs/facets';
	return '/photo-sets/facets';
}

// The file route reads a repeat as "and" with a pipe for "or"; the entity routes, as "or".
export function picksAreRepeated(subject: Subject): boolean {
	return subject !== 'asset';
}

// Whether a wall's words reach its counts as a name prefix; on files `q` is the query language.
export function wordsAreANamePrefix(subject: Subject): boolean {
	return subject !== 'asset' && subject !== 'download';
}

/** One answer for every facet route; an alias, so a dropped field is a build error. */
export type FacetValue = components['schemas']['FacetValue'];

export type FacetCounts = components['schemas']['FacetCounts'];

/** Every facet, across every noun, for the two lookups that are given a key and nothing else. */
const EVERY_FACET: readonly Facet[] = Object.values(BY_SUBJECT).flat();

/** What a dimension is called, so both spellings (`hair`, `hair_color`) read the same. */
export function facetLabel(key: string, subject?: Subject): string {
	return declared(key, subject)?.label ?? key;
}

/** The glyph a dimension wears, wherever it is drawn. Nothing for a key no noun declares. */
export function facetIcon(key: string, subject?: Subject): IconName | undefined {
	return declared(key, subject)?.icon;
}

/* The wall's own entry first: `parent` is a Site's Network and a tag's Part of. */
function declared(key: string, subject?: Subject): Facet | undefined {
	const own = subject ? BY_SUBJECT[subject].find((one) => one.key === key) : undefined;
	return own ?? EVERY_FACET.find((one) => one.key === key);
}

/** The facet parameters in an address for this noun; repeats stay repeats. */
export function facetParams(
	subject: Subject,
	params: ReadonlyURLSearchParams
): Record<string, string[]> {
	const wanted: Record<string, string[]> = {};
	for (const key of facetKeys(subject)) {
		const held = params.getAll(key).filter((one) => one.trim() !== '');
		if (held.length > 0) wanted[key] = asSent(subject, key, held);
	}
	return wanted;
}

// The field naming a kind of thing; the value is its name, so a shared name filters to both.
const FIELD_OF: Record<EntityKind, string> = {
	person: 'people',
	tag: 'tags',
	site: 'sites',
	collection: 'collections',
	photo_set: 'photo_sets',
	song: 'songs'
};

/** The field that names this kind of thing on a wall of files. */
export function fieldOf(kind: EntityKind): string {
	return FIELD_OF[kind];
}

// Fields a file can hold several of; any other keeps the screen's value (`bothNarrowings`).
const MANY_PER_FILE: ReadonlySet<string> = new Set(Object.values(FIELD_OF));

/*
 * The address cannot remove a screen's own constraint, so both apply as AND. Repeated, never
 * comma-joined, so a minus or a pipe is never read as part of a name.
 */
export function bothNarrowings(
	fromAddress: Record<string, string | string[]>,
	own: Record<string, string>
): Record<string, string | string[]> {
	const asked: Record<string, string | string[]> = { ...fromAddress };
	for (const [key, value] of Object.entries(own)) {
		const held = asked[key];
		if (held === undefined || !MANY_PER_FILE.has(key)) {
			asked[key] = value;
			continue;
		}
		const both = [value, ...(Array.isArray(held) ? held : [held])];
		const kept = both.filter((one, at) => both.indexOf(one) === at);
		asked[key] = kept.length === 1 ? value : kept;
	}
	return asked;
}

/** What a page asks with beside what its address holds: nothing on Browse. */
export function besideTheAddress(
	query: Record<string, string>,
	chosen: Record<string, string | string[]>
): Record<string, string> {
	return Object.fromEntries(
		Object.entries(query).filter(([name, value]) => ![chosen[name] ?? []].flat().includes(value))
	);
}

// A History line's files (`?filed=<site>~<source>~<day>[~<box>]`), decided on the server.

/** The three parameters, in the order their chips are drawn. */
export const FILING_PARAMETERS = ['filed', 'tagged', 'named'] as const;
export type FilingParameter = (typeof FILING_PARAMETERS)[number];

/** One line's group, read back off the address. */
export interface Filing {
	parameter: FilingParameter;
	subject: string;
	/** Null where somebody did it by hand: the line with no source. */
	source: string | null;
	/** `YYYY-MM-DD`, the UTC day the History counts by; null on the undated line. */
	day: string | null;
	/** Which stash-box, on a stash-box's line that names one. */
	box: string | null;
}

/** The address value as the group it names, or null where it is not one. */
export function readFiling(parameter: FilingParameter, value: string): Filing | null {
	const [subject, source, day, ...rest] = value.split('~');
	if (!subject || source === undefined || day === undefined) return null;
	if (day && !/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
	return {
		parameter,
		subject,
		source: source || null,
		day: day || null,
		/* Everything after the third separator: a box's name may hold one. */
		box: rest.length ? rest.join('~') : null
	};
}

/** What each parameter says before the name, and what it calls a thing it cannot name. */
const FILING_WORDS: Record<FilingParameter, { verb: string; unnamed: string }> = {
	filed: { verb: 'filed under', unnamed: 'a Site' },
	tagged: { verb: 'tagged', unnamed: 'a Tag' },
	named: { verb: 'named as', unnamed: 'somebody' }
};

/** The label on the chip's lead, which is its dimension: "filed under", "tagged", "named as". */
export function filingField(parameter: FilingParameter): string {
	return FILING_WORDS[parameter].verb;
}

/* Who did it, in the History's words, as `sentences.filed_under` attributes them. */
function filingActor(filing: Filing): string {
	if (filing.source === null) return 'by hand';
	if (filing.source === 'stash_box') return `by ${filing.box ?? 'a stash-box'}`;
	return 'by Sift';
}

/** The chip's value, "<name> by Sift on <day>"; with no name known it says "a Site". */
export function filingLabel(filing: Filing, name: string | null): string {
	const who = name ?? FILING_WORDS[filing.parameter].unnamed;
	const when = filing.day ? ` on ${calendarDay(filing.day)}` : ', with no date recorded';
	return `${who} ${filingActor(filing)}${when}`;
}
