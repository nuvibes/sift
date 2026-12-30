// SPDX-License-Identifier: AGPL-3.0-or-later
/* What stands in front of what, over the whole app: every named layer, from the back. */
import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

const css = readFileSync('src/app.css', 'utf8');
const layers = [...css.matchAll(/^\s*--z-([a-z-]+): (\d+);/gm)].map(
	([, name, at]) => [name, Number(at)] as const
);

it('stands every named layer in one order, no two on one level', () => {
	const inOrder = [...layers].sort(([, one], [, other]) => one - other);
	expect(inOrder.map(([name]) => name)).toEqual([
		'sticky',
		'bar',
		'bar-panel',
		'popover',
		'mini-player',
		'asset-veil',
		'asset-sheet',
		'settings-veil',
		'settings-sheet',
		'settings-close',
		'drawer',
		'dialog-veil',
		'dialog-sheet',
		'tip',
		// Under a menu: a toast comes by itself, and would lie over the rows of one that was opened.
		'toast',
		'menu',
		'tooltip',
		'drop-overlay',
		'shutter',
		'window-chrome'
	]);
	expect(new Set(layers.map(([, at]) => at)).size).toBe(layers.length);
});
