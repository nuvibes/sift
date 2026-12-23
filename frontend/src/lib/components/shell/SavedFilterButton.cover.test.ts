import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import type { SavedSearch } from '$lib/search/saved-searches.svelte';
import SavedFilterButton from './SavedFilterButton.svelte';

const KEPT: SavedSearch = {
	id: 'one',
	name: 'runway clips',
	query: 'username=01ARZ3NDEKTSV4RRFFQ69G5FAV',
	kind: 'asset'
};

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

function draw(props: Partial<ComponentProps<typeof SavedFilterButton>> = {}): void {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(SavedFilterButton, {
		target: host,
		props: { kept: KEPT, onapply: vi.fn(), ...props }
	}) as Record<string, unknown>;
	flushSync();
}

it('says a filter kept on a username holds one username, without its id', async () => {
	draw();

	host.querySelector('.name')!.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	const chips = await vi.waitFor(() => {
		flushSync();
		const found = [...document.querySelectorAll('[role="tooltip"] .chip')];
		expect(found.length).toBeGreaterThan(0);
		return found;
	});

	expect(chips).toHaveLength(1);
	expect(words(chips[0])).toContain('one username');
	expect(words(chips[0])).not.toContain('01ARZ3');
});

it('hands the filter over for editing from its menu, without applying it', () => {
	const onedit = vi.fn();
	const onapply = vi.fn();
	draw({ onedit, onapply });

	host
		.querySelector('button.more')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const rows = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
	expect(rows.map(words)).toEqual(['Edit']);
	rows[0].click();
	flushSync();

	expect(onedit).toHaveBeenCalledExactlyOnceWith(KEPT);
	expect(onapply).not.toHaveBeenCalled();
});
