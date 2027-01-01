import type { IconName } from '$lib/design/icons';

export interface Facet {
	key: string;
	label: string;
	icon: IconName;
	span?: boolean;
	admin?: boolean;
	names?: 'site' | 'tag';
	retired?: boolean;
	type?: string;
}

const ADDED_FACET: Facet = { key: 'added', label: 'Added', icon: 'calendar_clock', span: true };

export const FACETS = [
	{ key: 'media', label: 'Media type', icon: 'camera_roll' },
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode' },
	{ key: 'people', label: 'People', icon: 'person' },
	{ key: 'in', label: 'Folder', icon: 'folder' },
	{ key: 'rating', label: 'Rating', icon: 'star' },
	{ key: 'fav', label: 'Favorites', icon: 'favorite' },
	{ key: 'sharing', label: 'Sharing status', icon: 'group', admin: true },
	{ key: 'o_count', label: 'O count', icon: 'water_drop' },
	{ key: 'viewed', label: 'View status', icon: 'undereye' },
	{ key: 'loops', label: 'Loops', icon: 'all_inclusive' },
	{ key: 'resolution', label: 'Resolution', icon: '4k' },
	{ key: 'duration', label: 'Duration', icon: 'schedule' },
	{ key: 'size', label: 'File size', icon: 'hard_disk' },
	{ key: 'sites', label: 'Sites', icon: 'public' },
	{ key: 'usernames', label: 'Usernames', icon: 'alternate_email' },
	{ key: 'collections', label: 'Collections', icon: 'box' },
	{ key: 'photo_sets', label: 'Photo Sets', icon: 'photo_library' },
	{ key: 'songs', label: 'Music', icon: 'music_note_2' },
	{ key: 'artists', label: 'Artists', icon: 'artist' },
	{ key: 'filetype', label: 'File type', icon: 'file_png' },
	{ key: 'vcodec', label: 'Video codec', icon: 'av1' },
	{ key: 'acodec', label: 'Audio codec', icon: 'audio_file' },
	{ key: 'music', label: 'Music', icon: 'music_note_2', retired: true },
	{ key: 'orientation', label: 'Orientation', icon: 'mobile_rotate' },
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ADDED_FACET,
	{ key: 'enrichment', label: 'Asked a stash-box', icon: 'backlight_low' },
	{ key: 'left_out', label: 'Failed', icon: 'hide_image' },
	{ key: 'released', label: 'Released', icon: 'event' },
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
	{ key: 'pmv', label: 'PMV creator', icon: 'cinematic_blur', type: 'pmv_creator' }
] as const;

const LINKED_FACET: Facet = {
	key: 'linked',
	label: 'Stash-box link',
	icon: 'link',
	retired: true
};

const RATING_FACET: Facet = { key: 'rating', label: 'Rating', icon: 'star' };
const FAVORITES_FACET: Facet = { key: 'fav', label: 'Favorites', icon: 'favorite' };

const SHARING_FACET: Facet = {
	key: 'sharing',
	label: 'Sharing status',
	icon: 'group',
	admin: true
};

const ASKED_FACET: Facet = { key: 'enrichment', label: 'Asked a stash-box', icon: 'backlight_low' };

const PERSON_FACETS: readonly Facet[] = [
	{ key: 'gender', label: 'Gender', icon: 'wc' },
	{ key: 'hair_color', label: 'Hair color', icon: 'face_3', type: 'hair' },
	{ key: 'eye_color', label: 'Eye color', icon: 'visibility', type: 'eyes' },
	{ key: 'ethnicity', label: 'Ethnicity', icon: 'diversity_2' },
	{ key: 'country', label: 'Nationality', icon: 'flag', type: 'nationality' },
	{ key: 'breast_type', label: 'Breast type', icon: 'eyeglasses_3', type: 'breasts' },
	{ key: 'height_cm', label: 'Height', icon: 'people_size_increase', type: 'height' },
	{ key: 'age', label: 'Age', icon: 'cake' },
	{ key: 'career_start_year', label: 'Career start', icon: 'work_history' },
	{ key: 'pmv_creator', label: 'PMV creator', icon: 'cinematic_blur' },
	{ key: 'usernames', label: 'Usernames', icon: 'alternate_email' },
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode', names: 'tag' },
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ASKED_FACET,
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET,
	{ key: 'disagrees', label: 'Stash-box disagreements', icon: 'data_info_alert', admin: true },
	LINKED_FACET
];

const SITE_FACETS: readonly Facet[] = [
	{ key: 'parent', label: 'Network', icon: 'hub', names: 'site', type: 'network' },
	{ key: 'tags', label: 'Tags', icon: 'shoppingmode', names: 'tag' },
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	{ key: 'usernames', label: 'Usernames', icon: 'alternate_email' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ASKED_FACET,
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET,
	{ key: 'disagrees', label: 'Stash-box disagreements', icon: 'data_info_alert', admin: true },
	LINKED_FACET
];

const TAG_FACETS: readonly Facet[] = [
	{ key: 'category', label: 'Category', icon: 'category' },
	{ key: 'parent', label: 'Part of', icon: 'shoppingmode', names: 'tag', type: 'part_of' },
	{ key: 'enriched', label: 'Enriched by', icon: 'backlight_low' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ASKED_FACET,
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET,
	{ key: 'disagrees', label: 'Stash-box disagreements', icon: 'data_info_alert', admin: true },
	LINKED_FACET
];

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
const SONG_FACETS: readonly Facet[] = [
	{ key: 'artists', label: 'Artists', icon: 'artist' },
	{ key: 'cover', label: 'Has a cover photo', icon: 'photo_library' },
	{ key: 'created', label: 'Created by', icon: 'inventory_2' },
	ADDED_FACET,
	RATING_FACET,
	FAVORITES_FACET,
	SHARING_FACET
];

const DOWNLOAD_FACETS: readonly Facet[] = [
	{ key: 'site', label: 'Site', icon: 'public', admin: true, type: 'sites' }
];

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

export function typeOf(column: Facet): string {
	return column.type ?? column.key;
}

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

export function cardsSaid(subject: Subject, count: number): string {
	return `${count.toLocaleString()} ${count === 1 ? NOUN[subject] : NOUNS[subject]}`;
}

const EVERY_CARD = null;

type Lacks = string | null;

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

export function lacksSaid(subject: Subject, column: Facet): Lacks | undefined {
	const lacks = LACKS[typeOf(column)];
	return lacks !== null && typeof lacks === 'object' ? lacks[subject] : lacks;
}

export function emptyColumnSaid(subject: Subject, key: string): string {
	const column = BY_SUBJECT[subject].find((one) => one.key === key);
	const lacks = column && lacksSaid(subject, column);
	if (lacks === undefined) return "There's nothing to filter by here.";
	return lacks === null
		? `There aren't any ${NOUNS[subject]} to filter.`
		: `No ${NOUN[subject]} here ${lacks}.`;
}

export const NOT_YET = 'not available on this page';

const NOT_IN_THE_LIBRARY = "downloads aren't in your library yet";

export const ADMIN_ONLY = 'only admins can use this filter';

const ALIKE = 'every file here has the same value';
const ALL_ALIKE: Record<string, string> = {
	loops: 'every file here has a Loop',
	fav: 'every file here is a favorite'
};

interface FilterType {
	about: readonly Subject[];
	why?: Partial<Record<Subject, string>>;
}

const ONE_CARD_EACH = (noun: string) => `each card here is one ${noun}`;

const FILES: readonly Subject[] = ['asset'];
const PEOPLE: readonly Subject[] = ['asset', 'person'];
const THINGS: readonly Subject[] = ['person', 'site', 'tag', 'collection', 'photo_set', 'song'];
const EVERY: readonly Subject[] = ['asset', ...THINGS];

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

export function means(type: string, subject: Subject): boolean {
	return FILTER_TYPES[type].about.includes(subject);
}

export function declaredWhy(subject: Subject, type: string): string | undefined {
	return FILTER_TYPES[type].why?.[subject];
}

function listed(subjects: readonly Subject[]): string {
	const words = subjects.map((one) => NOUNS[one]);
	return words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;
}

export const FILTER_TYPE_IDS: readonly string[] = Object.keys(FILTER_TYPES);

export interface Greyed {
	type: string;
	label: string;
	icon: IconName;
	why: string;
}

function firstColumn(type: string): Facet | undefined {
	for (const columns of Object.values(BY_SUBJECT)) {
		const found = columns.find((one) => !one.retired && typeOf(one) === type);
		if (found) return found;
	}
	return undefined;
}

export function whyNot(subject: Subject, type: string): string {
	const declared = FILTER_TYPES[type];
	const own = declared.why?.[subject];
	if (own !== undefined) return own;
	if (declared.about.includes(subject)) return NOT_YET;
	if (subject === 'download') return NOT_IN_THE_LIBRARY;
	return `describes ${listed(declared.about.filter((one) => one !== 'download'))}, not ${NOUNS[subject]}`;
}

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

export function reasonRank(why: string): number {
	if (why === NOT_YET) return 0;
	if (why === ADMIN_ONLY) return 1;
	if (why === ALIKE || Object.values(ALL_ALIKE).includes(why)) return 2;
	return 3;
}
