// SPDX-License-Identifier: AGPL-3.0-or-later

import { ANCHOR, NEAR } from '$lib/grid/anchor';
import { taken, written } from '$lib/search/query-parts';
import { quoted } from '$lib/search/quoting';

export type FilterField = 'people' | 'tags' | 'sites' | 'collections';

const PLACE: readonly string[] = [ANCHOR, NEAR, 'offset'];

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
