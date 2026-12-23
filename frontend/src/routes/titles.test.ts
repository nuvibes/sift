// SPDX-License-Identifier: AGPL-3.0-or-later
/* A tab says which page it holds, by the name the rail and the page's heading use. */
import { existsSync, readFileSync } from 'node:fs';

import { expect, it } from 'vitest';

import { LIBRARY_ROWS, RAIL_NAV } from '$lib/components/shell/nav';

/** Pages of their own that a phone or another window reaches, and no row of the rail. */
const ELSEWHERE = [
	{ href: '/library', label: 'Library' },
	{ href: '/more', label: 'More' },
	{ href: '/remote', label: 'Remote' }
];

const drawnAt = (href: string): string => {
	const plain = `src/routes${href}/+page.svelte`;
	return existsSync(plain) ? plain : `src/routes${href}/[[section]]/+page.svelte`;
};

const pages = new Map(
	[...RAIL_NAV, ...LIBRARY_ROWS, ...ELSEWHERE].map((one) => [one.href, one.label])
);

it.each([...pages])('%s names its tab %s', (href, label) => {
	const said = /<title>([^<]*)<\/title>/.exec(readFileSync(drawnAt(href), 'utf8'))?.[1];
	expect(said === '{INSIGHTS_WORDS.title}' ? 'Insights' : said).toBe(label);
});
