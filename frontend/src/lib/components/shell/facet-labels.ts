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

const BOX_NAMES: Record<string, string> = {
	stashdb: 'StashDB',
	pmvstash: 'PMVStash',
	fansdb: 'FansDB'
};

export function boxRowLabel(name: string): string {
	return `Stash-box: ${name}`;
}

const BOX_ROWS: Record<string, string> = Object.fromEntries(
	Object.entries(BOX_NAMES).map(([slug, name]) => [slug, boxRowLabel(name)])
);

const LABELS: Record<string, Record<string, string>> = {
	media: { image: 'Photos', video: 'Videos', gif: 'GIFs' },
	viewed: {
		yes: 'Viewed',
		done: 'Viewed',
		none: 'Not viewed',
		finished: 'Done',
		started: 'In progress',
		continue: 'Continue watching'
	},
	sharing: {
		shared: 'Shared',
		restricted: 'Restricted',
		none: 'Not shared',
		any: 'Shared or restricted'
	},
	rating: { none: 'Not rated', any: 'Rated' },
	orientation: { landscape: 'Landscape', portrait: 'Portrait', square: 'Square' },
	fav: { yes: 'Favorite', no: 'Not a favorite' },
	loops: { any: 'Has Loops', none: 'No Loops' },
	songs: { any: 'Has a Song', none: 'No Song' },
	tags: { any: 'Has Tags', none: 'No Tags' },
	people: { any: 'Has people', none: 'No people' },
	sites: { any: 'Has a Site', none: 'No Site' },
	collections: { any: 'In a Collection', none: 'In no Collection' },
	photo_sets: { any: 'In a Photo Set', none: 'In no Photo Set' },
	left_out: {
		thumbnails: 'Thumbnails',
		previews: 'Hover previews',
		sprites: 'Scrubber strips',
		fingerprints: 'Fingerprints',
		faces: 'Faces',
		meaning: 'Smart Search',
		watermarks: 'Watermarks'
	},
	enriched: {
		stash: 'A stash-box',
		faces: 'Sift, from a face',
		folder: 'Sift, from a folder name',
		filename: 'Sift, from a filename',
		watermark: 'Sift, from a watermark',
		metadata: 'Sift, from file metadata',
		acoustid: 'AcoustID, from the music',
		download: 'Sift, from a download',
		swap: 'Sift, from a Swap',
		library: 'Sift, from a library folder',
		mirror: 'Sift, from a folder named after a username',
		produced: 'Sift, while creating a copy',
		archive: 'Sift, from a .zip file',
		shoot: 'Sift: from a shoot',
		music_lookup: 'Sift, from AcoustID',
		facial_fingerprints: 'Sift, from facial fingerprints',
		stash_library: 'Sift, from a Stash library',
		stash_unattached: 'Sift, from a Stash library without any files',
		none: 'Not enriched',
		...BOX_ROWS
	},
	created: {
		sift: 'Sift',
		me: 'You',
		stash_unattached: 'From Stash, without any files',
		...BOX_NAMES
	},
	enrichment: {
		local: 'Kept local',
		never: 'Never asked',
		today: 'Asked today',
		week: 'Asked this week',
		month: 'Asked this month',
		older: 'Asked longer ago'
	},
	linked: { yes: 'Enriched by a stash-box', no: 'Not enriched' },
	cover: { yes: 'Has a cover photo', no: 'No cover photo' },
	disagrees: { yes: 'Has disagreements', no: 'None' },
	pmv_creator: { yes: 'PMV creator', no: 'Not a PMV creator' },
	pmv: { yes: 'PMV creator', no: 'Not a PMV creator' },
	usernames: { yes: 'Has usernames', no: 'No usernames' },
	mine: { yes: 'Yours', no: 'Shared with you', guests: "Guests' Collections" }
};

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

const NAMED_COUNTRIES = new Set(['nationality', 'country']);

const HEIGHT_BANDS = new Set(['height', 'height_cm']);

function titleCased(word: string): string {
	return word
		.toLowerCase()
		.split(/[\s_]+/)
		.filter(Boolean)
		.map((part) => part.charAt(0).toUpperCase() + part.slice(1))
		.join(' ');
}

const NAMED_BY_THE_SERVER = new SvelteMap<string, string>();
const REMEMBER_AT_MOST = 2000;

function nameKey(facet: string, value: string): string {
	return `${facet} ${value}`;
}

export function facetNameKnown(facet: string, value: string): boolean {
	return NAMED_BY_THE_SERVER.has(nameKey(facet, value));
}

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
		metadata: 'quick_reference',
		acoustid: 'music_note_2',
		music_lookup: 'music_note_2',
		download: 'download',
		swap: 'swap_horiz',
		library: 'folder',
		mirror: 'content_copy',
		produced: 'auto_fix_high',
		archive: 'inbox',
		shoot: 'photo_library',
		...BOX_ICONS
	},
	created: {
		sift: 'auto_awesome',
		me: 'account_circle',
		stash_unattached: 'link_off',
		...BOX_ICONS
	}
};

export const VALUE_GLYPH_FACETS: readonly string[] = Object.keys(VALUE_ICONS);

export function facetValueIcon(facet: string, value: string): IconName | undefined {
	const made = facet === 'created' ? FILE_MAKERS[value] : undefined;
	if (made) return madeIcon(made.via, made.act);
	if (facet === 'created' && SIFT_MADE_BY.has(value)) return madeIcon(value);
	return VALUE_ICONS[facet]?.[value];
}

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

const FILE_MAKERS: Readonly<Record<string, { readonly via: string; readonly act?: string }>> = {
	compress: { via: 'produced', act: 'compress' },
	edit: { via: 'produced', act: 'edit' },
	swap: { via: 'swap' },
	download: { via: 'download' },
	library: { via: 'library' }
};

export const MADE_ACTS: Readonly<
	Record<string, { readonly icon: IconName; readonly label: string }>
> = {
	compress: { icon: 'compress', label: 'Sift, while compressing files' },
	edit: { icon: 'design_services', label: 'Sift, while editing files' }
};

export function madeIcon(via: string, act?: string | null): IconName | undefined {
	return (
		(via === 'produced' && act ? MADE_ACTS[act]?.icon : undefined) ??
		facetValueIcon('enriched', via)
	);
}

export function madeLabel(via: string, act?: string | null): string {
	return (
		(via === 'produced' && act ? MADE_ACTS[act]?.label : undefined) ??
		facetValueLabel('enriched', via)
	);
}

export function boxIcon(box: string | null | undefined): IconName | undefined {
	return box ? BOX_ICONS[box] : undefined;
}

export function afterWords(row: string): string {
	return row.replace(/^(An?|The) /, (article) => article.toLowerCase());
}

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
	if (HEIGHT_BANDS.has(facet)) return heightBand(value, appearance.units);
	if (TITLE_CASED.has(facet)) return titleCased(value);
	return value;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

function addedLabel(value: string): string {
	const [from = '', to = '', ...rest] = value.split('..');
	if (rest.length > 0 || !value.includes('..')) return value;
	if (![from, to].every((end) => end === '' || DAY.test(end)) || (!from && !to)) return value;
	if (from && to) {
		return from === to ? calendarDay(from) : `${calendarDay(from)} to ${calendarDay(to)}`;
	}
	return from ? `from ${calendarDay(from)}` : `until ${calendarDay(to)}`;
}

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

const DURATION_BANDS: Record<string, string> = {
	'0s..<1m': 'Under 1 minute',
	'1m..<3m': '1 to 3 minutes',
	'3m..<5m': '3 to 5 minutes',
	'5m..<15m': '5 to 15 minutes',
	'15m..<30m': '15 to 30 minutes',
	'30m..<60m': '30 to 60 minutes',
	'60m+': '60 minutes or more'
};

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

const SIZE_BANDS: Record<string, string> = {
	'0..<1mb': 'Under 1 MB',
	'1mb..<10mb': '1 to 10 MB',
	'10mb..<100mb': '10 to 100 MB',
	'100mb..<1gb': '100 MB to 1 GB',
	'1gb..<5gb': '1 to 5 GB',
	'5gb+': '5 GB or more'
};

const SIZE_BEFORE: Record<string, string> = {
	'0..<10mb': 'Under 10 MB',
	'1gb+': 'Over 1 GB'
};

function sizeBandLabel(value: string): string {
	return SIZE_BANDS[value] ?? SIZE_BEFORE[value] ?? value;
}

function ratingRows(): string[] {
	const best = Array.from({ length: ratingScale.stars }, (_, at) => ratingScale.stars - at);
	return ['none', ...best.map((star) => ratingScale.range(star))];
}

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

export function bandOrder(facet: string): readonly string[] | null {
	if (facet === 'duration') return Object.keys(DURATION_BANDS);
	if (facet === 'size') return Object.keys(SIZE_BANDS);
	if (facet === 'rating') return ratingRows();
	return null;
}

const COUNTED_UP: ReadonlySet<string> = new Set(['age', 'o_count']);

export function countsUp(facet: string): boolean {
	return COUNTED_UP.has(facet);
}

export type { Facet, Subject } from './filter-types';

export function facetsFor(subject: Subject): readonly Facet[] {
	return BY_SUBJECT[subject].filter((one) => !one.retired);
}

export function facetNames(subject: Subject, key: string): 'site' | 'tag' | undefined {
	return BY_SUBJECT[subject].find((one) => one.key === key)?.names;
}

export function facetKeys(subject: Subject): readonly string[] {
	return BY_SUBJECT[subject].map((one) => one.key);
}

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

export function picksAreRepeated(subject: Subject): boolean {
	return subject !== 'asset';
}

export function wordsAreANamePrefix(subject: Subject): boolean {
	return subject !== 'asset' && subject !== 'download';
}

export type FacetValue = components['schemas']['FacetValue'];

export type FacetCounts = components['schemas']['FacetCounts'];

const EVERY_FACET: readonly Facet[] = Object.values(BY_SUBJECT).flat();

export function facetLabel(key: string, subject?: Subject): string {
	return declared(key, subject)?.label ?? key;
}

export function facetIcon(key: string, subject?: Subject): IconName | undefined {
	return declared(key, subject)?.icon;
}

function declared(key: string, subject?: Subject): Facet | undefined {
	const own = subject ? BY_SUBJECT[subject].find((one) => one.key === key) : undefined;
	return own ?? EVERY_FACET.find((one) => one.key === key);
}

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

const FIELD_OF: Record<EntityKind, string> = {
	person: 'people',
	tag: 'tags',
	site: 'sites',
	collection: 'collections',
	photo_set: 'photo_sets',
	song: 'songs'
};

export function fieldOf(kind: EntityKind): string {
	return FIELD_OF[kind];
}

const MANY_PER_FILE: ReadonlySet<string> = new Set(Object.values(FIELD_OF));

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

export function besideTheAddress(
	query: Record<string, string>,
	chosen: Record<string, string | string[]>
): Record<string, string> {
	return Object.fromEntries(
		Object.entries(query).filter(([name, value]) => ![chosen[name] ?? []].flat().includes(value))
	);
}

export const FILING_PARAMETERS = ['filed', 'tagged', 'named'] as const;
export type FilingParameter = (typeof FILING_PARAMETERS)[number];

export interface Filing {
	parameter: FilingParameter;
	subject: string;
	source: string | null;
	day: string | null;
	box: string | null;
}

export function readFiling(parameter: FilingParameter, value: string): Filing | null {
	const [subject, source, day, ...rest] = value.split('~');
	if (!subject || source === undefined || day === undefined) return null;
	if (day && !/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
	return {
		parameter,
		subject,
		source: source || null,
		day: day || null,
		box: rest.length ? rest.join('~') : null
	};
}

const FILING_WORDS: Record<FilingParameter, { verb: string; unnamed: string }> = {
	filed: { verb: 'filed under', unnamed: 'a Site' },
	tagged: { verb: 'tagged', unnamed: 'a Tag' },
	named: { verb: 'named as', unnamed: 'somebody' }
};

export function filingField(parameter: FilingParameter): string {
	return FILING_WORDS[parameter].verb;
}

function filingActor(filing: Filing): string {
	if (filing.source === null) return 'by hand';
	if (filing.source === 'stash_box') return `by ${filing.box ?? 'a stash-box'}`;
	return 'by Sift';
}

export function filingLabel(filing: Filing, name: string | null): string {
	const who = name ?? FILING_WORDS[filing.parameter].unnamed;
	const when = filing.day ? ` on ${calendarDay(filing.day)}` : ', with no date recorded';
	return `${who} ${filingActor(filing)}${when}`;
}
