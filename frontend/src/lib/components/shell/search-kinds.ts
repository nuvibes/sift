import type { IconName } from '$lib/design/icons';
import { QUERY_KIND, type Row } from '$lib/search/search.svelte';
import { facetIcon } from './facet-labels';

interface RowKind {
	name: string;
	icon?: IconName;
}

export const FILE_KIND = 'file';
export const WORDS_KIND = 'text';
export const MORE_KIND = 'more';

export const ROW_KINDS: Readonly<Record<string, RowKind>> = {
	[QUERY_KIND]: { name: 'Recent search', icon: 'history' },
	[FILE_KIND]: { name: 'File', icon: 'videocam' },
	[WORDS_KIND]: { name: 'Words', icon: 'match_case' },
	[MORE_KIND]: { name: 'More', icon: 'expand_more' },

	people: { name: 'Person' },
	sites: { name: 'Site' },
	tags: { name: 'Tag' },
	collections: { name: 'Collection' },
	photo_sets: { name: 'Photo Set' },
	songs: { name: 'Song' },
	in: { name: 'Folder' },
	music: { name: 'Music' },
	media: { name: 'Media type' },
	filetype: { name: 'File type' },
	loops: { name: 'Loops' },
	rating: { name: 'Rating' },
	o_count: { name: 'O count' },
	fav: { name: 'Favorites' },
	sharing: { name: 'Sharing status' },
	added: { name: 'Added' },
	duration: { name: 'Duration' },
	resolution: { name: 'Resolution' },
	size: { name: 'File size', icon: 'hard_disk' },
	vcodec: { name: 'Video codec' },
	acodec: { name: 'Audio codec' },
	title: { name: 'Title', icon: 'titlecase' },
	filename: { name: 'Filename', icon: 'article' },
	viewed: { name: 'View status' },
	orientation: { name: 'Orientation' },
	enriched: { name: 'Enriched by' },
	enrichment: { name: 'Asked a stash-box' },
	created: { name: 'Created by' },
	gender: { name: 'Gender' },
	hair: { name: 'Hair color' },
	eyes: { name: 'Eye color' },
	ethnicity: { name: 'Ethnicity' },
	nationality: { name: 'Nationality' },
	breasts: { name: 'Breast type' },
	pmv: { name: 'PMV creator', icon: 'cinematic_blur' },
	pmv_creator: { name: 'PMV creator', icon: 'cinematic_blur' },
	height: { name: 'Height' },
	age: { name: 'Age' },
	career: { name: 'Career start' },
	usernames: { name: 'Username' },
	artists: { name: 'Artist' },
	released: { name: 'Released' },
	network: { name: 'Network' },
	same_music: { name: 'Same music', icon: 'music_note_2' },
	like: { name: 'Similar to this', icon: 'image_search' },
	left_out: { name: 'Failed' },
	unnamed_face: { name: 'Face still unnamed' }
};

const UNKNOWN: Required<RowKind> = { name: 'Filter', icon: 'filter_alt' };

function rowKindKey(row: Row): string {
	if (row.kind === 'recent') return row.remembered.kind;
	if (row.kind === 'more') return MORE_KIND;
	if (row.kind === 'text') return WORDS_KIND;
	if (row.kind === 'match' && row.match.opens === FILE_KIND) return FILE_KIND;
	const field = row.kind === 'filter' ? row.filter.field : row.match.field;
	return field ?? '';
}

export function kindOf(key: string): Required<RowKind> {
	const known = ROW_KINDS[key];
	if (known === undefined) return UNKNOWN;
	return { name: known.name, icon: known.icon ?? facetIcon(key) ?? UNKNOWN.icon };
}

export function rowKind(row: Row): Required<RowKind> {
	return kindOf(rowKindKey(row));
}
