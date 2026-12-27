import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { savedSearches, type SavedSearch } from '$lib/search/saved-searches.svelte';
import SavedFilters from './SavedFilters.svelte';

const KEPT: SavedSearch = { id: 'one', name: 'runway clips', query: 'tags=runway', kind: 'asset' };

let host: HTMLElement;
let mounted: Record<string, unknown> | undefined;
const onapply = vi.fn();

beforeEach(() => {
	onapply.mockReset();
	savedSearches.items = [{ ...KEPT }];
	savedSearches.loaded = true;
	savedSearches.editing = null;
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(SavedFilters, {
		target: host,
		props: { current: 'tags=beach', onapply, editable: true }
	}) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = undefined;
	savedSearches.items = [];
	savedSearches.loaded = false;
	savedSearches.editing = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

function pick(label: string): void {
	host
		.querySelector('.menu-dots')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	[...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')]
		.find((one) => words(one) === label)!
		.click();
	flushSync();
}

it('opens a filter for editing as a draft of its own words, and filters nothing with it', () => {
	pick('Edit');

	expect(savedSearches.editing).toEqual({
		id: 'one',
		name: 'runway clips',
		draft: 'tags=runway',
		kind: 'asset'
	});
	expect(host.querySelector('[aria-label="Editing a saved filter"]')?.textContent).toContain(
		'runway'
	);
	expect(onapply).not.toHaveBeenCalled();
});
