/* Where a letter begins in a wall in name order: asked of the wall's own list, whose `prefix` finds
 * the names that start with it and whose `from` says where a row stands. */

import { api, type ApiPath } from '$lib/api/client';

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

/** Pinned rows lead every order, so the first of a letter is looked for past this many. */
const PAST_PINS = 50;

interface Listed {
	items: { id: string; pinned?: boolean | null }[];
	offset: number;
}

export type NameOrder = 'name_az' | 'name_za';

export function isNameOrder(sort: string): sort is NameOrder {
	return sort === 'name_az' || sort === 'name_za';
}

/** The position of the first name under `letter`, or under the next letter that has one; null past
 *  the last. `#` is what stands before the letters: the list's first row, or in Z to A its last. */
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
