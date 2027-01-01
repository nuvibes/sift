import { api, type ApiPath } from '$lib/api/client';

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

const PAST_PINS = 50;

interface Listed {
	items: { id: string; pinned?: boolean | null }[];
	offset: number;
}

type NameOrder = 'name_az' | 'name_za';

export function isNameOrder(sort: string): sort is NameOrder {
	return sort === 'name_az' || sort === 'name_za';
}

export async function firstOfLetter(
	path: ApiPath,
	narrowing: Record<string, string[]>,
	sort: NameOrder,
	letter: string
): Promise<number | null> {
	const ahead = sort === 'name_az' ? [...LETTERS] : [...LETTERS].reverse();
	if (letter === '#') return sort === 'name_az' ? 0 : null;
	for (const one of ahead.slice(ahead.indexOf(letter))) {
		const named = await api.get<Listed>(path, {
			query: { ...narrowing, prefix: one, sort, limit: PAST_PINS, offset: 0 }
		});
		const first = named.items.find((row) => !row.pinned);
		if (!first) continue;
		const placed = await api.get<Listed>(path, {
			query: { ...narrowing, sort, limit: 1, from: first.id }
		});
		return placed.offset;
	}
	return null;
}
