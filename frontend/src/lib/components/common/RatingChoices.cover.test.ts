// SPDX-License-Identifier: AGPL-3.0-or-later
/* The ratings as rows of a right-click menu, which hears the choice and shuts. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, getAllContexts, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { ratingScale } from '$lib/library/rating.svelte';
import ContextMenu from './ContextMenu.svelte';
import RatingChoices from './RatingChoices.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
const onpick = vi.fn();

async function open(rating: number | null): Promise<HTMLElement[]> {
	const children = createRawSnippet(() => ({ render: () => '<div>a file</div>' }));
	/* The rows are the menu's own only with its contexts, so they are handed on. */
	const items = createRawSnippet(() => ({
		render: () => '<div></div>',
		setup: (target) => {
			const rows = mount(RatingChoices, {
				target,
				props: { menu: true, rating, onpick },
				context: getAllContexts()
			});
			return () => void unmount(rows, { outro: false });
		}
	}));
	drawn = mount(ContextMenu, { target: host, props: { children, items } }) as Record<
		string,
		unknown
	>;
	flushSync();
	host
		.querySelector('[data-context-menu-trigger]')!
		.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	return vi.waitFor(() => {
		flushSync();
		const found = rows();
		if (found.length === 0) throw new Error('the menu is not open yet');
		return found;
	});
}

const rows = () => [...document.querySelectorAll<HTMLElement>('.choice')];

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	ratingScale.stars = 5;
	onpick.mockReset();
});

it('are announced one choice of several, the rating held being the chosen one', async () => {
	const choices = await open(8);
	expect(choices.map((one) => one.getAttribute('role'))).toEqual([
		...Array.from({ length: 5 }, () => 'menuitemradio'),
		'menuitem'
	]);
	expect(choices.map((one) => one.getAttribute('aria-label') ?? words(one))).toEqual([
		'5 stars',
		'4 stars',
		'3 stars',
		'2 stars',
		'1 star',
		'No rating'
	]);
	expect(choices.map((one) => one.getAttribute('aria-checked'))).toEqual([
		'false',
		'true',
		'false',
		'false',
		'false',
		null
	]);
});

it('hand back the stored number and shut the menu', async () => {
	const choices = await open(null);
	expect(choices, 'a rating nobody gave was offered to be taken away').toHaveLength(5);
	choices[2].click();
	expect(onpick).toHaveBeenCalledExactlyOnceWith(6);
	await vi.waitFor(() => {
		flushSync();
		expect(rows()).toHaveLength(0);
	});
});

it('hand back the number itself where the account rates out of ten', async () => {
	ratingScale.stars = 10;
	const choices = await open(null);
	choices.find((one) => words(one) === '7')!.click();
	expect(onpick).toHaveBeenCalledExactlyOnceWith(7);
});

it('take the rating away from the last row, which is not a zero', async () => {
	const choices = await open(8);
	choices[5].click();
	expect(onpick).toHaveBeenCalledExactlyOnceWith(null);
});
