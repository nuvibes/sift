// SPDX-License-Identifier: AGPL-3.0-or-later
/* The phone's search over files: a field to press, saying what it searches and then what was asked. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const at = vi.hoisted(() => ({ url: 'http://localhost/browse' }));
vi.mock('$app/state', () => ({
	page: {
		get url() {
			return new URL(at.url);
		},
		state: {},
		route: { id: '/browse' }
	}
}));

import { searchBox } from '$lib/search/search.svelte';
import { screenBar } from './screen-bar.svelte';
import SearchDoor from './SearchDoor.svelte';

const wall = Symbol('wall');
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	screenBar.release(wall);
	document.body.innerHTML = '';
});

function draw(url: string, count?: number): HTMLButtonElement {
	at.url = `http://localhost${url}`;
	screenBar.publish(wall, { filterable: true, count });
	drawn = mount(SearchDoor, { target: document.body }) as Record<string, unknown>;
	flushSync();
	return document.querySelector('button')!;
}

it('says how many files Browse searches, and opens the search', () => {
	const door = draw('/browse', 2522);
	expect(door.textContent).toContain('Search 2,522 files');
	expect(door.getAttribute('aria-label')).toBe('Search 2,522 files');
	const before = searchBox.sheetWanted;
	door.click();
	expect(searchBox.sheetWanted).toBe(before + 1);
});

it('says no count while there is none, nor on a wall the search is wider than', () => {
	expect(draw('/browse').getAttribute('aria-label')).toBe('Search');
	unmount(drawn!);
	document.body.innerHTML = '';
	expect(draw('/browse', 0).getAttribute('aria-label')).toBe('Search');
	unmount(drawn!);
	document.body.innerHTML = '';
	expect(draw('/favorites', 12).getAttribute('aria-label')).toBe('Search');
});

it('keeps what was searched for written', () => {
	const door = draw('/browse?q=beach%20party', 7);
	expect(door.querySelector('.label')?.textContent?.trim()).toBe('beach party');
	expect(door.getAttribute('aria-label')).toBe('Search: beach party');
	expect(door.closest('.asked')).not.toBeNull();
});
