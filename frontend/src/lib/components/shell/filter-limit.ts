// SPDX-License-Identifier: AGPL-3.0-or-later

import names from './counted-parameters.json';
import { taken } from '$lib/search/query-parts';
import { besideTheAddress, FILING_PARAMETERS } from './facet-labels';

const COUNTED: ReadonlySet<string> = new Set(names);
const FILINGS: ReadonlySet<string> = new Set(FILING_PARAMETERS);

export const OWN = 'own';

export function filtersIn(query: Record<string, string | string[]>, typed: number): number {
	let held = typed;
	const own = [query[OWN]].flat()[0];
	for (const [name, value] of Object.entries(query)) {
		const given = [value].flat();
		if (COUNTED.has(name)) {
			const each = given.map((one) => taken(one).values.length);
			held += each.reduce((sum, one) => sum + one, 0);
			if (own === name && each.includes(1)) held -= 1;
		}
		if (FILINGS.has(name)) held += new Set(given.map((one) => one.trim()).filter(Boolean)).size;
	}
	return held;
}

export function ownFilter(
	query: Record<string, string>,
	chosen: Record<string, string | string[]>
): { [OWN]?: string } {
	const its = besideTheAddress(query, chosen);
	const held = Object.keys(its).filter((name) => COUNTED.has(name) && its[name]);
	const own = held.find((name) => !(name in chosen)) ?? held.at(-1);
	return own === undefined ? {} : { [OWN]: own };
}

export function filtersFull(most: number): string {
	return `You can use up to ${most} filters. Remove one to add another.`;
}
