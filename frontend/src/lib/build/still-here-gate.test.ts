// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A page about one thing moves the person only while they are still on it: every `goto` and
 * `leaveFor` under `routes/<kind>/[id]/`, and on the face group's screen, stands under an `if` that
 * asks `stillHere`'s answer. A page's own `$derived` id keeps its last value once the page is taken
 * down, so a comparison with it is always true there.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC = resolve(__dirname, '../..');

const PAGES = [
	...readdirSync(join(SRC, 'routes'), { recursive: true, encoding: 'utf8' })
		.map((one) => one.replaceAll('\\', '/'))
		.filter((one) => /\[id\]\/\+page\.svelte$/.test(one))
		.map((one) => `routes/${one}`),
	'lib/components/faces/PileDetail.svelte'
];

const MOVES = /\b(?:goto|leaveFor|history\.(?:back|go))\(/g;

/** The moves in `source` whose own statement asks nothing about where the person is. */
export function unguarded(source: string): string[] {
	const found: string[] = [];
	for (const move of source.matchAll(MOVES)) {
		const before = source.slice(0, move.index);
		const from = Math.max(before.lastIndexOf(';'), before.lastIndexOf('}'));
		if (!/\bif \([^;]*\bhere\([^;]*$/.test(before.slice(from + 1)))
			found.push(source.slice(move.index).split('\n')[0]);
	}
	return found;
}

describe('a page about one thing', () => {
	it('is found, all six kinds and the face group', () => {
		expect(PAGES.length).toBeGreaterThanOrEqual(7);
		expect(PAGES).toContain('routes/people/[id]/+page.svelte');
	});

	it.each(PAGES)('%s moves nobody who has left it', (file) => {
		expect(unguarded(readFileSync(join(SRC, file), 'utf8'))).toEqual([]);
	});

	it.each([
		["await remove(one);\nif (one === personId) await leaveFor('/people');", 1],
		['onmerged={(into) => goto(`/people/${into}`)}', 1],
		["if (here(one)) say();\nawait leaveFor('/people');", 1],
		["await remove(one);\nif (moved && here(one)) await leaveFor('/people');", 0],
		['if (here(one)) {\n\tawait goto(home);\n}', 0]
	])('reads %j as %i', (source, count) => {
		expect(unguarded(source)).toHaveLength(count);
	});
});
