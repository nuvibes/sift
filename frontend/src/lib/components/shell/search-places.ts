import type { Remembered, Row } from '$lib/search/search.svelte';

const PLACES: Record<string, { subject: 'id' | 'value'; page: (subject: string) => string }> = {
	file: { subject: 'id', page: (one) => `/asset/${one}` },
	people: { subject: 'id', page: (one) => `/people/${one}` },
	sites: { subject: 'id', page: (one) => `/sites/${one}` },
	platforms: { subject: 'id', page: (one) => `/sites/${one}` },
	collections: { subject: 'id', page: (one) => `/collections/${one}` },
	tags: { subject: 'value', page: (one) => `/browse?tags=${encodeURIComponent(one)}` },
	in: { subject: 'value', page: (one) => `/browse?in=${encodeURIComponent(one)}` },
	music: { subject: 'value', page: (one) => `/browse?music=${encodeURIComponent(one)}` }
};

export function placeOf(row: Row, token: string | null | undefined): Remembered | null {
	if (row.kind !== 'match') return null;
	if (token != null) return null;
	const { field, id, value, opens } = row.match;
	const kind = opens === 'file' ? 'file' : field;
	if (kind == null) return null;
	const place = PLACES[kind];
	if (place === undefined) return null;
	const subject = place.subject === 'id' ? id : value;
	if (!subject) return null;
	return { kind, subject, label: value };
}

export function pageFor(remembered: Remembered): string | null {
	return PLACES[remembered.kind]?.page(remembered.subject) ?? null;
}

export function leaves(row: Row, token: string | null | undefined): boolean {
	if (row.kind === 'recent') return pageFor(row.remembered) !== null;
	return placeOf(row, token) !== null;
}
