// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Picked people, tags, Sites or collections added to the Files wall's filter, never in place of
 * it. A named parameter where one value can say the whole of it, else a typed clause in `q`.
 */

import { ANCHOR, NEAR } from '$lib/grid/anchor';
import { taken, written } from '$lib/search/query-parts';
import { quoted } from '$lib/search/quoting';

/** The fields a picked card adds itself to, by its name. */
export type FilterField = 'people' | 'tags' | 'sites' | 'collections';

/** Where the wall stood, which a new question does not keep. */
const PLACE: readonly string[] = [ANCHOR, NEAR, 'offset'];

/**
 * The Files wall's address with these names added to `search` (its query string): files with
 * any of them, or with `all` of them, and whatever was filtering it still filtering it.
 */
export function addedToFilter(
	search: string,
	field: FilterField,
	names: readonly string[],
	all: boolean
): string {
	const params = new URLSearchParams(search);
	for (const name of PLACE) params.delete(name);
	const wanted = [...new Set(names.map((name) => name.trim()).filter(Boolean))];
	if (wanted.length === 0) return spelled(params);
	const every = all || wanted.length === 1;
	const held = params.getAll(field);

	if (held.length === 0) {
		params.set(
			field,
			written({ excluded: false, all: every && wanted.length > 1, values: wanted })
		);
		return spelled(params);
	}
	/* One value or a list of demands takes more demands; a list of choices, or a refusal, cannot
	   say "and one of these" in the same value, so the clause is typed beside it instead. */
	const before = held.length === 1 ? taken(held[0]) : null;
	if (before && !before.excluded && (before.all || before.values.length === 1) && every) {
		const values = [...new Set([...before.values, ...wanted])];
		params.set(field, written({ excluded: false, all: values.length > 1, values }));
		return spelled(params);
	}
	const clause = `${field}:${wanted.map(quoted).join(every ? ',' : '|')}`;
	const typed = (params.get('q') ?? '').trim();
	params.set('q', typed ? `${typed} ${clause}` : clause);
	return spelled(params);
}

function spelled(params: URLSearchParams): string {
	const search = params.toString();
	return `/browse${search ? `?${search}` : ''}`;
}
