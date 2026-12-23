/* A selection bar's buttons: the rating on it, and a phone's columns, where a group opens a sheet. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { phoneWidth } from './phone-width.svelte';
import VerbButtons from './VerbButtons.svelte';
import type { Verb } from './verbs';

const PICKED = ['f1', 'f2'];
const rate = vi.fn();
const run = vi.fn();

const RATING: Verb = { id: 'rate', label: 'Rating', icon: 'star', stars: true, rating: null, rate };
const GROUP: Verb = {
	id: 'more',
	label: 'Add to',
	icon: 'settings',
	children: [{ id: 'one', label: 'marram', icon: 'shoppingmode', run }]
};

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	rate.mockReset();
	run.mockReset();
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

function draw(...verbs: Verb[]): HTMLButtonElement[] {
	drawn = mount(VerbButtons, { target: document.body, props: { verbs, ids: PICKED } }) as Record<
		string,
		unknown
	>;
	flushSync();
	return [...document.querySelectorAll('button')];
}

const until = <T>(read: () => T | null | undefined): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = read();
		if (!found) throw new Error('not shown yet');
		return found;
	});

describe('the rating', () => {
	it('says what the files share, and gives them all the one pressed', async () => {
		const [mark] = draw({ ...RATING, rating: 6 });
		expect(mark.getAttribute('aria-label')).toBe('Rating: 3 out of 5');
		mark.click();
		(await until(() => document.querySelector<HTMLElement>('[aria-label="5 stars"]'))).click();
		expect(rate).toHaveBeenCalledExactlyOnceWith(PICKED, 10);
	});

	it('is taken from them all by the last row', async () => {
		const [mark] = draw({ ...RATING, rating: 6 });
		mark.click();
		const none = await until(() =>
			[...document.querySelectorAll<HTMLElement>('.choice')].find(
				(one) => words(one) === 'No rating'
			)
		);
		none.click();
		expect(rate).toHaveBeenCalledExactlyOnceWith(PICKED, null);
	});

	it('wears its word on a phone only, and nothing given is said to be nothing', () => {
		const [wide] = draw({ ...RATING, rating: undefined });
		expect(wide.getAttribute('aria-label')).toBe('Rating: not rated');
		expect(wide.querySelector('.words')).toBeNull();
		unmount(drawn!, { outro: false });

		phoneWidth.yes = true;
		const [narrow] = draw(RATING);
		expect(narrow.querySelector('.words')?.textContent).toBe('Rating');
	});
});

describe('a group on a phone', () => {
	it('is a column with its glyph and word, whose rows act on everything picked', async () => {
		phoneWidth.yes = true;
		const [door] = draw(GROUP);
		expect(words(door)).toBe('Add to');
		expect(door.firstElementChild).not.toBeNull();
		expect(document.querySelector('.menu-sheet')).toBeNull();

		door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		const sheet = await until(() => document.querySelector<HTMLElement>('.menu-sheet'));
		expect(sheet.querySelector('.menu-sheet-head')?.textContent?.trim()).toBe('Add to');
		const row = sheet.querySelector<HTMLElement>('[role="menuitem"]')!;
		expect(words(row)).toBe('marram');
		row.click();
		expect(run).toHaveBeenCalledExactlyOnceWith(PICKED);
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('.menu-sheet')).toBeNull();
		});
	});
});
