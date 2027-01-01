import type { RecapCard } from '$lib/library/recaps.svelte';

export const FAMILIES = [
	'viewing',
	'people',
	'sites',
	'organizing',
	'theater',
	'downloads',
	'alongside'
] as const;
export type Family = (typeof FAMILIES)[number];
type Swatch = 'a' | 'b' | 'c';

export const HUES: Record<Family, readonly [number, number, number]> = {
	viewing: [245, 262, 280],
	people: [355, 12, 30],
	sites: [181, 196, 212],
	organizing: [62, 78, 95],
	theater: [286, 302, 320],
	downloads: [132, 148, 165],
	alongside: [225, 245, 265]
};

const KIND_FAMILY: Partial<Record<RecapCard['kind'], Family>> = {
	top_person: 'people',
	top_five: 'people',
	race: 'people',
	top_site: 'sites',
	top_tag: 'organizing',
	sift_did: 'organizing',
	rated: 'organizing',
	o: 'organizing',
	theater: 'theater',
	theater_files: 'theater',
	downloads: 'downloads',
	alongside: 'alongside'
};

export function familyOf(kind: RecapCard['kind']): Family {
	return KIND_FAMILY[kind] ?? 'viewing';
}

function apart(one: number, other: number): number {
	const turn = Math.abs(one - other) % 360;
	return Math.min(turn, 360 - turn);
}

export function swatchOf(family: Family, hue: number | null | undefined): Swatch {
	if (hue === null || hue === undefined || !Number.isFinite(hue)) return 'b';
	const hues = HUES[family];
	const near = hues.map((one) => apart(one, hue));
	return (['a', 'b', 'c'] as const)[near.indexOf(Math.min(...near))];
}

export const GROUND_MOST = 6;

export function groundOf(cards: readonly RecapCard[]): string[] {
	const found = new Set<string>();
	const file = (cover: string | null | undefined) => {
		if (cover && cover.startsWith('/api/assets/')) found.add(cover);
	};
	for (const card of cards) {
		if (card.hidden) continue;
		file(card.cover);
		for (const row of card.rows ?? []) file(row.cover);
	}
	return [...found].slice(0, GROUND_MOST);
}
