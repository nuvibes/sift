/* The recaps an account has: each with its days and its cards, and a way to the rest. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import RecapHeads from './RecapHeads.svelte';

vi.mock('$lib/library/recaps.svelte', () => ({
	recapShelf: {
		loaded: true,
		load: async () => {},
		recaps: [
			{ id: 'week/2', title: 'Your week', span: '6 to 12 May', cards: 1 },
			{ id: 'week/1', title: 'Your week', span: null, cards: 7 },
			{ id: 'month/4', title: 'Your month', span: null, cards: 9 }
		]
	}
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

function draw(limit?: number) {
	drawn = mount(RecapHeads, { target: document.body, props: { limit } }) as Record<string, unknown>;
	flushSync();
	return [...document.querySelectorAll('a')].map((one) => [words(one), one.getAttribute('href')]);
}

it('names the newest few and leads to all of them', () => {
	expect(draw(2)).toEqual([
		['Your week 6 to 12 May 1 card', '/insights/recaps/week%2F2'],
		['Your week 7 cards', '/insights/recaps/week%2F1'],
		['All 3 recaps', '/insights/recaps']
	]);
});

it('names every one, with nowhere further to go, where there is no limit', () => {
	expect(draw().map(([said]) => said)).toEqual([
		'Your week 6 to 12 May 1 card',
		'Your week 7 cards',
		'Your month 9 cards'
	]);
});
