/*
 * THE ONE LIST OF FILTERS: every wall's columns, in the order its panel draws them, and every
 * filter type a wall does not offer, with why, so no wall is ever silently without one.
 */

import type { IconName } from '$lib/design/icons';

/** One dimension a column can show: its token, what it is called, and the mark it wears. */
export interface Facet {
	/** The query language's own word for it, which is also the parameter a pick writes. */
	key: string;
	label: string;
	/** The glyph on the chooser's row and on the chip. The same one the search dropdown draws. */
	icon: IconName;
	/** A range rather than a set of values to tick, so the panel draws a calendar. */
	span?: boolean;
	/** Only an admin may ask about it, so it is left out rather than drawn and refused. */
	admin?: boolean;
	/** What the values are ids of, so the chip can ask that page for a name. */
	names?: 'site' | 'tag';
	/** Still filtered by on the server but no longer a column: drawn only as a chip. */
	retired?: boolean;
	/** The filter type, where this wall's word for it differs (`hair_color` is Hair color). */
	type?: string;
}

/*
 * When a file was imported, or a thing created: a span (`span`, read by both the column and the
 * fetch so nothing groups by a date), called "Added" as the query language calls it.
 */
const ADDED_FACET: Facet = { key: 'added', label: 'Added', icon: 'calendar_clock', span: true };

// The file dimensions; the server refuses a token not on its own copy of the list.
export const FACETS = [
	{ key: 'media', label: 'Media type', icon: 'camera_roll' },
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode' },
	{ key: 'people', label: 'People', icon: 'person' },
	{ key: 'in', label: 'Folder', icon: 'folder' },
	{ key: 'rating', label: 'Rating', icon: 'star' },
	/* Whether this account hearted the file: the heart's own glyph, as on the Favorites wall. */
	{ key: 'fav', label: 'Favorites', icon: 'favorite' },
	/* Beside the heart, as on every other wall. Left out for anybody else, whom the server refuses. */
	{ key: 'sharing', label: 'Sharing status', icon: 'group', admin: true },
	/* The O counter, one row per count, in ascending order (see `countsUp`). */
	{ key: 'o_count', label: 'O count', icon: 'water_drop' },
	/* "View status": a heading that is one of the answers reads as a filter for it. */
	{ key: 'viewed', label: 'View status', icon: 'undereye' },
	/* Whether a Loop has been marked in the file: the Loops screen's own glyph. */
	{ key: 'loops', label: 'Loops', icon: 'all_inclusive' },
	{ key: 'resolution', label: 'Resolution', icon: '4k' },
	{ key: 'duration', label: 'Duration', icon: 'schedule' },
	/* Bands, because no two files share a byte count, as for Duration, Resolution and Height. */
	{ key: 'size', label: 'File size', icon: 'hard_disk' },
	{ key: 'sites', label: 'Sites', icon: 'public' },
	{ key: 'usernames', label: 'Usernames', icon: 'alternate_email' },
	{ key: 'collections', label: 'Collections', icon: 'box' },
	/* The pictures that arrived together, beside the other way a library is grouped. */
	{ key: 'photo_sets', label: 'Photo Sets', icon: 'photo_library' },
	/* The song a file carries: the Music page's own glyph and word. */
	{ key: 'songs', label: 'Music', icon: 'music_note_2' },
	{ key: 'artists', label: 'Artists', icon: 'artist' },
	{ key: 'filetype', label: 'File type', icon: 'file_png' },
	{ key: 'vcodec', label: 'Video codec', icon: 'av1' },
	{ key: 'acodec', label: 'Audio codec', icon: 'audio_file' },
	/* Retired: the Music column groups the same files; kept so old links still narrow. */
	{ key: 'music', label: 'Music', icon: 'music_note_2', retired: true },
	{ key: 'orientation', label: 'Orientation', icon: 'mobile_rotate' },
	/* Who wrote without a person; Enrich's glyph, as `auto_fix_high` is one of its rows'. */
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	/* Who made the file, in the column every wall carries; rows wear each maker's mark. */
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ADDED_FACET,
	/*
	 * The file's dates and network, then the person's facets asked through the people on it. The
	 * `enrichment` rows (when asked) stay apart from `enriched` (who wrote), which would overlap.
	 */
	{ key: 'enrichment', label: 'Asked a stash-box', icon: 'backlight_low' },
	/* What Sift could not make for the file, as the Importing pane counts it. */
	{ key: 'left_out', label: 'Failed', icon: 'hide_image' },
	{ key: 'released', label: 'Released', icon: 'event' },
	/* No `produced` column: almost no file has a production date. */
	{ key: 'network', label: 'Network', icon: 'hub' },
	{ key: 'gender', label: 'Gender', icon: 'wc' },
	{ key: 'hair', label: 'Hair color', icon: 'face_3' },
	{ key: 'eyes', label: 'Eye color', icon: 'visibility' },
	{ key: 'ethnicity', label: 'Ethnicity', icon: 'diversity_2' },
	{ key: 'nationality', label: 'Nationality', icon: 'flag' },
	{ key: 'breasts', label: 'Breast type', icon: 'eyeglasses_3' },
	{ key: 'height', label: 'Height', icon: 'people_size_increase' },
	{ key: 'age', label: 'Age', icon: 'cake' },
	{ key: 'career', label: 'Career start', icon: 'work_history', type: 'career_start_year' },
	/* Typed `pmv:`, so a row is a filter somebody could have written. */
	{ key: 'pmv', label: 'PMV creator', icon: 'cinematic_blur', type: 'pmv_creator' }
] as const;

/** Retired: `enriched` replaced it, but a saved `?linked=yes` must still filter. */
const LINKED_FACET: Facet = {
	key: 'linked',
	label: 'Stash-box link',
	icon: 'link',
	retired: true
};

/* The viewer's own stars and heart on every wall of things, read as the file wall's two columns. */
const RATING_FACET: Facet = { key: 'rating', label: 'Rating', icon: 'star' };
const FAVORITES_FACET: Facet = { key: 'fav', label: 'Favorites', icon: 'favorite' };

/* Admin-only, on all five walls whose rows can be shared, placed before the disagreements. */
const SHARING_FACET: Facet = {
	key: 'sharing',
	label: 'Sharing status',
	icon: 'group',
	admin: true
};

/* When a box was last read for the row: the file wall's bands, without Kept local or Never. */
const ASKED_FACET: Facet = { key: 'enrichment', label: 'Asked a stash-box', icon: 'backlight_low' };

const PERSON_FACETS: readonly Facet[] = [
	{ key: 'gender', label: 'Gender', icon: 'wc' },
	{ key: 'hair_color', label: 'Hair color', icon: 'face_3', type: 'hair' },
	{ key: 'eye_color', label: 'Eye color', icon: 'visibility', type: 'eyes' },
	{ key: 'ethnicity', label: 'Ethnicity', icon: 'diversity_2' },
	// Labelled Nationality rather than Country: it is the person's own, not where a file came from.
	{ key: 'country', label: 'Nationality', icon: 'flag', type: 'nationality' },
	{ key: 'breast_type', label: 'Breast type', icon: 'eyeglasses_3', type: 'breasts' },
	{ key: 'height_cm', label: 'Height', icon: 'people_size_increase', type: 'height' },
	// Worked out from the birth date by the server, in bands, because an exact age is not a set.
	{ key: 'age', label: 'Age', icon: 'cake' },
	/* "Career start", since "Career" over a list of years reads as how long one lasted. */
	{ key: 'career_start_year', label: 'Career start', icon: 'work_history' },
	/* The glyph of the mark beside their name, so the column, the chip and the badge are one. */
	{ key: 'pmv_creator', label: 'PMV creator', icon: 'cinematic_blur' },
	/* As on the Sites wall: a username this viewer is shown. */
	{ key: 'usernames', label: 'Usernames', icon: 'alternate_email' },
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode', names: 'tag' },
	/* One row per box that wrote to it, as boxes may disagree. */
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	/* The nearest picture glyph, shared with a column never on one panel with this. */
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	/* Which box made the row, apart from which described it since. */
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ASKED_FACET,
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET,
	/* Last and admin-only: settling one is an admin's to do. */
	{ key: 'disagrees', label: 'Stash-box disagreements', icon: 'data_info_alert', admin: true },
	// Last, and never drawn: the panel is built from the columns and this is not one.
	LINKED_FACET
];

const SITE_FACETS: readonly Facet[] = [
	/* "Network", not "Parent", which describes the data's shape. */
	{ key: 'parent', label: 'Network', icon: 'hub', names: 'site', type: 'network' },
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode', names: 'tag' },
	/* As on the People wall. */
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	{ key: 'usernames', label: 'Usernames', icon: 'alternate_email' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	/* As on the People wall. */
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ASKED_FACET,
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET,
	/* As on the People wall. */
	{ key: 'disagrees', label: 'Stash-box disagreements', icon: 'data_info_alert', admin: true },
	// Last, and never drawn: the panel is built from the columns and this is not one.
	LINKED_FACET
];

const TAG_FACETS: readonly Facet[] = [
	{ key: 'category', label: 'Category', icon: 'category' },
	/* The tag this one is filed under, named in the record's word. */
	{ key: 'parent', label: 'Part of', icon: 'shoppingmode', names: 'tag', type: 'part_of' },
	/* As on the People wall. */
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ASKED_FACET,
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET,
	/* As on the People wall. */
	{ key: 'disagrees', label: 'Stash-box disagreements', icon: 'data_info_alert', admin: true },
	// Last, and never drawn: the panel is built from the columns and this is not one.
	LINKED_FACET
];

/* Only a collection has Whose: a photo set has no column for it. */
const COLLECTION_FACETS: readonly Facet[] = [
	{ key: 'mine', label: 'Whose', icon: 'person', type: 'whose' },
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode', names: 'tag' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET
];
const PHOTO_SET_FACETS: readonly Facet[] = [
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode', names: 'tag' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET
];
/* A song's own column is who it credits, answered with the artist's name. */
const SONG_FACETS: readonly Facet[] = [
	{ key: 'artists', label: 'Artists', icon: 'artist' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET
];

/* The download queue's one column, its Site; the state is the tab strip. */
const DOWNLOAD_FACETS: readonly Facet[] = [
	{ key: 'site', label: 'Site', icon: 'public', admin: true, type: 'sites' }
];

/** Which noun a wall is showing, which is what decides the panel's columns. */
export type Subject =
	'asset' | 'person' | 'site' | 'tag' | 'collection' | 'photo_set' | 'song' | 'download';

export const BY_SUBJECT: Record<Subject, readonly Facet[]> = {
	asset: FACETS,
	person: PERSON_FACETS,
	site: SITE_FACETS,
	tag: TAG_FACETS,
	collection: COLLECTION_FACETS,
	photo_set: PHOTO_SET_FACETS,
	song: SONG_FACETS,
	download: DOWNLOAD_FACETS
};

/** The filter type a column is, which is its key unless the wall words it its own way. */
export function typeOf(column: Facet): string {
	return column.type ?? column.key;
}

/** What each wall's cards are, as a greyed row's reason names them. */
export const NOUNS: Record<Subject, string> = {
	asset: 'files',
	person: 'People',
	site: 'Sites',
	tag: 'Tags',
	collection: 'Collections',
	photo_set: 'Photo Sets',
	song: 'Songs',
	download: 'downloads'
};

/** One of a wall's cards, for a count of one. */
const NOUN: Record<Subject, string> = {
	asset: 'file',
	person: 'Person',
	site: 'Site',
	tag: 'Tag',
	collection: 'Collection',
	photo_set: 'Photo Set',
	song: 'Song',
	download: 'download'
};

/** "1,204 people", or "1 person": a count of a wall's cards in its own noun. */
export function cardsSaid(subject: Subject, count: number): string {
	return `${count.toLocaleString()} ${count === 1 ? NOUN[subject] : NOUNS[subject]}`;
}

/** A column every card has a value in: empty only where the wall is. */
const EVERY_CARD = null;

type Lacks = string | null;

/* What a card with no value in a column lacks, after "No file here", by filter type; a wall whose
 * column is about something else has its own words. `filter-types.test.ts` holds every column to it. */
const LACKS: Record<string, Lacks | Partial<Record<Subject, Lacks>>> = {
	media: EVERY_CARD,
	tags: EVERY_CARD,
	people: EVERY_CARD,
	in: 'is in a folder you can see',
	rating: EVERY_CARD,
	fav: EVERY_CARD,
	o_count: EVERY_CARD,
	viewed: EVERY_CARD,
	loops: EVERY_CARD,
	resolution: 'has a known resolution',
	duration: 'has a duration',
	size: 'has a known file size',
	sites: { asset: EVERY_CARD, download: 'has a Site' },
	collections: EVERY_CARD,
	photo_sets: EVERY_CARD,
	songs: EVERY_CARD,
	filetype: 'has a known file type',
	vcodec: 'has a known video codec',
	acodec: 'has a known audio codec',
	orientation: 'has a known orientation',
	enriched: EVERY_CARD,
	created: {
		asset: EVERY_CARD,
		person: 'was created by you, Sift or a stash-box',
		site: 'was created by you, Sift or a stash-box',
		tag: 'was created by you, Sift or a stash-box',
		collection: 'was created by you or Sift',
		photo_set: 'was created by you or Sift',
		song: 'was created by you or Sift'
	},
	/* Directly: a card can still be shared through something it is in. */
	sharing: {
		asset: EVERY_CARD,
		person: 'is shared or restricted directly',
		site: 'is shared or restricted directly',
		tag: 'is shared or restricted directly',
		collection: 'is shared or restricted directly',
		photo_set: 'is shared or restricted directly',
		song: 'is shared or restricted directly'
	},
	enrichment: {
		asset: EVERY_CARD,
		person: 'is linked to a stash-box',
		site: 'is linked to a stash-box',
		tag: 'is linked to a stash-box'
	},
	left_out: 'has failed',
	released: 'has a release date',
	network: { asset: 'is from a Site in a network', site: 'is in a network' },
	gender: { asset: 'has a Person with a known gender', person: 'has a known gender' },
	hair: { asset: 'has a Person with a known hair color', person: 'has a known hair color' },
	eyes: { asset: 'has a Person with a known eye color', person: 'has a known eye color' },
	ethnicity: { asset: 'has a Person with a known ethnicity', person: 'has a known ethnicity' },
	nationality: {
		asset: 'has a Person with a known nationality',
		person: 'has a known nationality'
	},
	breasts: { asset: 'has a Person with a known breast type', person: 'has a known breast type' },
	height: { asset: 'has a Person with a known height', person: 'has a known height' },
	age: { asset: 'has a Person with a known age', person: 'has a known age' },
	career_start_year: {
		asset: 'has a Person with a known career start',
		person: 'has a known career start'
	},
	pmv_creator: EVERY_CARD,
	usernames: { asset: 'has a username', person: EVERY_CARD, site: EVERY_CARD },
	cover: EVERY_CARD,
	disagrees: EVERY_CARD,
	category: 'has a category',
	part_of: 'is part of another Tag',
	whose: EVERY_CARD,
	artists: { asset: 'has a Song with an artist', song: 'has an artist' }
};

/** Whether a column says why it is empty in words of its own, for the test that every one does. */
export function lacksSaid(subject: Subject, column: Facet): Lacks | undefined {
	const lacks = LACKS[typeOf(column)];
	return lacks !== null && typeof lacks === 'object' ? lacks[subject] : lacks;
}

/** Why a column has nothing to pick. "here", as the filters already chosen decide it too. */
export function emptyColumnSaid(subject: Subject, key: string): string {
	const column = BY_SUBJECT[subject].find((one) => one.key === key);
	const lacks = column && lacksSaid(subject, column);
	if (lacks === undefined) return "There's nothing to filter by here.";
	return lacks === null
		? `There aren't any ${NOUNS[subject]} to filter.`
		: `No ${NOUN[subject]} here ${lacks}.`;
}

/** A filter that could mean something here and is not built yet: said, never left out. */
export const NOT_YET = 'not available on this page';

/** Why the download queue has no column but its Site: nothing in it is a file of the library. */
const NOT_IN_THE_LIBRARY = "downloads aren't in your library yet";

/** Why a guest sees an admin's column greyed: the server answers it to an admin only. */
export const ADMIN_ONLY = 'only admins can use this filter';

/** Why a column every row of this wall answers alike is greyed, by its key. */
const ALIKE = 'every file here has the same value';
const ALL_ALIKE: Record<string, string> = {
	loops: 'every file here has a Loop',
	fav: 'every file here is a favorite'
};

/** A filter type: the walls it means something on, and where a wall has its own reason. */
interface FilterType {
	/** Every wall it is a fact about: each offers it as a column, or says it is `NOT_YET`. */
	about: readonly Subject[];
	/** A wall's own reason, where "describes ..., not ..." would not be the true one. */
	why?: Partial<Record<Subject, string>>;
}

/** One card per thing: a column naming that kind of thing says nothing on its own wall. */
const ONE_CARD_EACH = (noun: string) => `each card here is one ${noun}`;

const FILES: readonly Subject[] = ['asset'];
/* A person's own facts, which a file has through the people in it. */
const PEOPLE: readonly Subject[] = ['asset', 'person'];
const THINGS: readonly Subject[] = ['person', 'site', 'tag', 'collection', 'photo_set', 'song'];
const EVERY: readonly Subject[] = ['asset', ...THINGS];

/*
 * EVERY FILTER TYPE, once. A wall offers a type by a column in its list above, or shows it greyed
 * with the reason this table gives; `filter-types.test.ts` holds every wall to every type.
 */
const FILTER_TYPES: Record<string, FilterType> = {
	media: { about: FILES },
	tags: {
		about: ['asset', 'person', 'site', 'collection', 'photo_set'],
		why: { tag: 'use the Part of filter for Tags instead', song: 'a Song has no Tags of its own' }
	},
	people: { about: FILES, why: { person: ONE_CARD_EACH('Person') } },
	in: { about: FILES },
	rating: { about: EVERY },
	fav: { about: EVERY },
	o_count: { about: FILES },
	viewed: { about: FILES },
	loops: { about: FILES },
	resolution: { about: FILES },
	duration: { about: FILES },
	size: { about: FILES },
	sites: {
		about: ['asset', 'download'],
		why: { site: 'use Network for a Site inside another Site' }
	},
	collections: { about: FILES, why: { collection: ONE_CARD_EACH('Collection') } },
	photo_sets: { about: FILES, why: { photo_set: ONE_CARD_EACH('Photo Set') } },
	songs: { about: FILES, why: { song: ONE_CARD_EACH('Song') } },
	filetype: { about: FILES },
	vcodec: { about: FILES },
	acodec: { about: FILES },
	orientation: { about: FILES },
	enriched: { about: ['asset', 'person', 'site', 'tag'] },
	created: { about: EVERY },
	added: { about: EVERY },
	sharing: { about: EVERY },
	enrichment: { about: ['asset', 'person', 'site', 'tag'] },
	left_out: { about: FILES },
	released: { about: FILES },
	network: { about: ['asset', 'site'] },
	gender: { about: PEOPLE },
	hair: { about: PEOPLE },
	eyes: { about: PEOPLE },
	ethnicity: { about: PEOPLE },
	nationality: { about: PEOPLE },
	breasts: { about: PEOPLE },
	height: { about: PEOPLE },
	age: { about: PEOPLE },
	career_start_year: { about: PEOPLE },
	pmv_creator: { about: PEOPLE },
	usernames: { about: ['asset', 'person', 'site'] },
	cover: { about: THINGS, why: { asset: 'a file has no separate cover photo' } },
	disagrees: { about: ['person', 'site', 'tag'] },
	category: { about: ['tag'] },
	part_of: { about: ['tag'] },
	whose: { about: ['collection'] },
	artists: { about: ['asset', 'song'] }
};

/** Whether a type means something on a wall, whether or not the wall offers it yet. */
export function means(type: string, subject: Subject): boolean {
	return FILTER_TYPES[type].about.includes(subject);
}

/** The reason the list itself gives a wall for a type, if it gives one. */
export function declaredWhy(subject: Subject, type: string): string | undefined {
	return FILTER_TYPES[type].why?.[subject];
}

/** Nouns as a sentence lists them: "files, people and Sites". */
function listed(subjects: readonly Subject[]): string {
	const words = subjects.map((one) => NOUNS[one]);
	return words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;
}

/** Every filter type there is, by its id. */
export const FILTER_TYPE_IDS: readonly string[] = Object.keys(FILTER_TYPES);

/** A filter type a wall does not offer, drawn greyed at the foot of its list with why. */
export interface Greyed {
	type: string;
	label: string;
	icon: IconName;
	why: string;
}

/** The first column of a type on any wall, which gives a greyed row its words and its mark. */
function firstColumn(type: string): Facet | undefined {
	for (const columns of Object.values(BY_SUBJECT)) {
		const found = columns.find((one) => !one.retired && typeOf(one) === type);
		if (found) return found;
	}
	return undefined;
}

/** Why a wall does not offer a type it has no column for. */
export function whyNot(subject: Subject, type: string): string {
	const declared = FILTER_TYPES[type];
	const own = declared.why?.[subject];
	if (own !== undefined) return own;
	/* Meant here and neither offered nor said to be coming: the gate refuses that. */
	if (declared.about.includes(subject)) return NOT_YET;
	if (subject === 'download') return NOT_IN_THE_LIBRARY;
	return `describes ${listed(declared.about.filter((one) => one !== 'download'))}, not ${NOUNS[subject]}`;
}

/**
 * Every type this wall shows greyed, by label: the types it has no column for, an admin's column
 * shown to anybody else, and a column every row here answers alike (`fixed`).
 */
export function greyedOn(
	subject: Subject,
	{ isAdmin, fixed = [] }: { isAdmin: boolean; fixed?: readonly string[] }
): Greyed[] {
	const columns = BY_SUBJECT[subject].filter((one) => !one.retired);
	const greyed: Greyed[] = [];
	for (const type of FILTER_TYPE_IDS) {
		const column = columns.find((one) => typeOf(one) === type);
		const shown = column ?? firstColumn(type);
		if (!shown) continue;
		let why: string | null = null;
		if (!column) why = whyNot(subject, type);
		else if (column.admin && !isAdmin) why = ADMIN_ONLY;
		else if (fixed.includes(column.key)) why = ALL_ALIKE[column.key] ?? ALIKE;
		if (why !== null) greyed.push({ type, label: shown.label, icon: shown.icon, why });
	}
	return greyed.sort(
		(one, other) =>
			reasonRank(one.why) - reasonRank(other.why) || one.label.localeCompare(other.label)
	);
}

/**
 * Where a reason puts its row, since the list shows a first few: what is coming, then what an
 * admin may use, then a column every row shares, then what this wall is not.
 */
export function reasonRank(why: string): number {
	if (why === NOT_YET) return 0;
	if (why === ADMIN_ONLY) return 1;
	if (why === ALIKE || Object.values(ALL_ALIKE).includes(why)) return 2;
	return 3;
}
