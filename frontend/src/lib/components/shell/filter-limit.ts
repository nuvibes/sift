// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * How many filters a search carries, counted as the server counts them against the most it takes,
 * so the panel can stop at the last one that fits. The number itself is the server's
 * (`facetCounts.most`), and a search past it is refused by the server in its own words.
 */

import names from './counted-parameters.json';
import { taken } from '$lib/search/query-parts';
import { FILING_PARAMETERS } from './facet-labels';

/* Every spelling the server reads a filter under, the older ones included; a test holds the two
   lists equal. */
const COUNTED: ReadonlySet<string> = new Set(names);
const FILINGS: ReadonlySet<string> = new Set(FILING_PARAMETERS);

/** The filters these parameters carry, one per value, beside the `typed` ones the server counted
 *  in the search words. */
export function filtersIn(query: Record<string, string | string[]>, typed: number): number {
	let held = typed;
	for (const [name, value] of Object.entries(query)) {
		const given = [value].flat();
		if (COUNTED.has(name)) for (const one of given) held += taken(one).values.length;
		/* The same History line twice is one filter. */
		if (FILINGS.has(name)) held += new Set(given.map((one) => one.trim()).filter(Boolean)).size;
	}
	return held;
}

/** Which of the filters a page asks with is the page itself, for the server to leave out of the count
 *  (`OWN` in `filter_parse.py`): `people` on a person's page, whatever else is chosen there. A page
 *  may repeat what the address chose, so a name the address has not is taken first. */
export function ownFilter(
	query: Record<string, string>,
	chosen: Record<string, unknown>
): { own?: string } {
	const held = Object.keys(query).filter((name) => COUNTED.has(name) && query[name]);
	const own = held.find((name) => !(name in chosen)) ?? held.at(-1);
	return own === undefined ? {} : { own };
}

/** Why the rows that would add a filter are greyed, once a search holds all it can. */
export function filtersFull(most: number): string {
	return `You've reached the ${most} filters a search can hold, so remove a filter to add another.`;
}
