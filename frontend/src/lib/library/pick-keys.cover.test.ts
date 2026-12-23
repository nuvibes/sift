// SPDX-License-Identifier: AGPL-3.0-or-later
/* The undo and select-all keys over a pick of folders inside a panel. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { Selection } from '$lib/components/common/selection.svelte';
import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
import { pickKeys } from './pick-keys';

const heard = vi.fn();
let selection: Selection;
let keys: (event: KeyboardEvent) => void;

beforeEach(() => {
	heard.mockReset();
	selection = new Selection();
	keys = pickKeys(new TileGesture(selection, () => ['a', 'b']), () => document.body);
	document.addEventListener('keydown', keys);
	window.addEventListener('keydown', heard);
});
afterEach(() => {
	document.removeEventListener('keydown', keys);
	window.removeEventListener('keydown', heard);
});

function press(key: string): KeyboardEvent {
	const event = new KeyboardEvent('keydown', {
		key,
		ctrlKey: true,
		bubbles: true,
		cancelable: true
	});
	document.body.dispatchEvent(event);
	return event;
}

it('answers them itself, so neither the browser nor the panel acts on them too', () => {
	selection.toggle('a');
	expect(press('a').defaultPrevented).toBe(true);
	expect([...selection.ids]).toEqual(['a', 'b']);
	expect(press('z').defaultPrevented).toBe(true);
	expect([...selection.ids]).toEqual(['a']);
	expect(heard).not.toHaveBeenCalled();
});

it('leaves an undo to the browser where there is no pick to take back', () => {
	expect(press('z').defaultPrevented).toBe(false);
	expect(heard).toHaveBeenCalledTimes(1);
});
