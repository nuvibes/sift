import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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
	vi.spyOn(savedSearches, 'rename').mockResolvedValue(undefined as never);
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

const nameBox = () =>
	host.querySelector<HTMLInputElement>('input[aria-label="Rename runway clips"]');

function press(label: string): void {
	host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!.click();
	flushSync();
}

function typeName(name: string): void {
	pick('Rename');
	const box = nameBox()!;
	expect(box.value).toBe('runway clips');
	box.value = name;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

describe('the marks inside the name being changed', () => {
	it('send the typed name from the tick', () => {
		typeName('harbor clips');
		press('Save the new name');

		expect(savedSearches.rename).toHaveBeenCalledExactlyOnceWith('one', 'harbor clips');
		expect(nameBox()).toBeNull();
	});

	it('send nothing from the cross, and the name typed is forgotten', () => {
		typeName('harbor clips');
		press('Keep the name runway clips');

		expect(savedSearches.rename).not.toHaveBeenCalled();
		expect(nameBox()).toBeNull();
		expect(host.textContent).toContain('runway clips');

		pick('Rename');
		expect(nameBox()!.value).toBe('runway clips');
	});
});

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
