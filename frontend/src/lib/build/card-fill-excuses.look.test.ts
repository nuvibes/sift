/* The card-fill gate's excuses are read: one whose file no longer paints the tone is refused. */

import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, it } from 'vitest';

import { EXCUSED, unlitCardsIn } from '../../../scripts/lib/card-fill.js';
import { withoutComments } from '../../../scripts/lib/tree.js';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

it('refuses an excuse the file no longer needs', () => {
	const drawer = 'lib/components/common/Drawer.svelte';
	expect(unlitCardsIn('.x { background: var(--sift-surface-3); }', drawer)).toEqual([
		expect.objectContaining({ what: expect.stringContaining('take it off the list') })
	]);
	expect(unlitCardsIn('.x { background: var(--sift-surface-2); }', drawer)).toEqual([]);
});

it('holds every excuse in the tree to a file that paints the tone', () => {
	for (const where of Object.keys(EXCUSED)) {
		const code = withoutComments(readFileSync(resolve(SOURCE, where), 'utf8'));
		expect(unlitCardsIn(code, where), where).toEqual([]);
	}
});
