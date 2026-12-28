// SPDX-License-Identifier: AGPL-3.0-or-later
/* The layers of what opens over the page: whatever can be opened from a surface is drawn over it. A
 * tip floats; a menu or a panel is opened by a press and draws over it. */
import { readFileSync } from 'node:fs';

import { expect, it } from 'vitest';

const sheet = readFileSync('src/app.css', 'utf8');
const drawer = readFileSync('src/lib/components/common/Drawer.svelte', 'utf8');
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

it('draws a drawer over the pages it opens from, and under all that can be opened from it', () => {
	const own = /\.drawer \{[^}]*z-index: var\(--z-([a-z-]+)\);/.exec(drawer)?.[1];
	expect(own).toBe('drawer');
	expect(drawer, 'its shield is on another layer').toContain('layer="drawer"');
	for (const under of ['popover', 'mini-player', 'asset-sheet', 'settings-close'])
		expect(rank('drawer'), under).toBeGreaterThan(rank(under));
	for (const over of ['dialog-veil', 'dialog-sheet', 'tip', 'menu', 'toast', 'tooltip'])
		expect(rank('drawer'), over).toBeLessThan(rank(over));
});

it('is not raised or lowered by the screen that opens a drawer', () => {
	const sources = import.meta.glob<string>('/src/**/*.svelte', {
		query: '?raw',
		import: 'default',
		eager: true
	});
	const moved = Object.entries(sources).filter(([, text]) => /[\s{;"]--z-[a-z-]+\s*:/.test(text));
	expect(moved.map(([where]) => where)).toEqual([]);
});
