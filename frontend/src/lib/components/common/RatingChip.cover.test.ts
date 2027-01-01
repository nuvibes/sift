import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import RatingChip from './RatingChip.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

it('draws its word under the star and the number, and stays named by the rating', () => {
	drawn = mount(RatingChip, {
		target: document.body,
		props: { rating: 8, label: 'These files', words: 'Rate' }
	}) as Record<string, unknown>;
	flushSync();

	const mark = document.querySelector('button.mark')!;
	expect([...mark.children].map((one) => one.className.split(' ')[0])).toEqual(['glyphs', 'words']);
	expect(mark.querySelector('.glyphs .figure')?.textContent).toBe('4');
	expect(mark.querySelector('.words')?.textContent).toBe('Rate');
	expect(mark.getAttribute('aria-label')).toBe('These files: 4 out of 5');
});

it('gives the picked rating as stored and shuts the chooser', async () => {
	const onchange = vi.fn();
	drawn = mount(RatingChip, {
		target: document.body,
		props: { rating: null, words: 'Rate', onchange }
	}) as Record<string, unknown>;
	flushSync();
	const chooser = () => document.querySelector('[role="group"][aria-label="Rating"]');

	document.querySelector<HTMLButtonElement>('button.mark')!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(chooser()).not.toBeNull();
	});
	chooser()!.querySelector<HTMLButtonElement>('[aria-label="3 stars"]')!.click();

	expect(onchange).toHaveBeenCalledExactlyOnceWith(6);
	await vi.waitFor(() => {
		flushSync();
		expect(chooser()).toBeNull();
	});
});

it('is the one button that says it opens the chooser', () => {
	drawn = mount(RatingChip, {
		target: document.body,
		props: { rating: null }
	}) as Record<string, unknown>;
	flushSync();

	const opens = [...document.querySelectorAll('[aria-haspopup]')];
	expect(opens.map((one) => one.className.split(' ')[0])).toEqual(['mark']);
});
