// SPDX-License-Identifier: AGPL-3.0-or-later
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
		'menu-shield',
		'toast',
		'menu',
		'tooltip',
		'drop-overlay',
		'shutter',
		'window-chrome'
	]);
	expect(new Set(layers.map(([, at]) => at)).size).toBe(layers.length);
});

it.each([
	['ContextMenu', 'menu'],
	['DateRange', 'menu'],
	['Popover', 'menu'],
	['Select', 'menu'],
	['SuggestInput', 'menu'],
	['LinkPreview', 'tip']
])('stands %s over a toast only where a press opened it', (name, layer) => {
	const drawn = readFileSync(`src/lib/components/common/${name}.svelte`, 'utf8');
	expect([...drawn.matchAll(/z-index: var\(--z-([a-z-]+)\)/g)].map(([, one]) => one)).toEqual([
		layer
	]);
});
