// SPDX-License-Identifier: AGPL-3.0-or-later
/* A tip floats; a menu or a panel is opened by a press and draws over it. */
import { readFileSync } from 'node:fs';

import { expect, it } from 'vitest';

const sheet = readFileSync('src/app.css', 'utf8');
const card = readFileSync('src/lib/components/common/TipCard.svelte', 'utf8');

function rank(name: string): number {
	const found = new RegExp(`--z-${name}:\\s*(\\d+);`).exec(sheet);
	if (!found) throw new Error(`no --z-${name} in the stylesheet`);
	return Number(found[1]);
}

it('draws a tip over a dialog it may point into, and under a menu or a panel opened over it', () => {
	expect(card).toContain('z-index: var(--z-tip);');
	expect(rank('tip')).toBeGreaterThan(rank('dialog-sheet'));
	expect(rank('tip')).toBeLessThan(rank('menu'));
});
