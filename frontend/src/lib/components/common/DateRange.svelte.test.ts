/* The calendar's two step buttons are named for what they do, over the library's bare words. */

import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import DateRange from './DateRange.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

it('names the two arrows Previous month and Next month', async () => {
	drawn = mount(DateRange, { target: document.body, props: {} }) as Record<string, unknown>;
	flushSync();
	document.querySelector<HTMLElement>('.open')?.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelectorAll('button.step')).toHaveLength(2);
	});
	expect(
		[...document.querySelectorAll('button.step')].map((one) => one.getAttribute('aria-label'))
	).toEqual(['Previous month', 'Next month']);
});
