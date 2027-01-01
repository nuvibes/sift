import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';

import RatingChoices from './RatingChoices.svelte';
import { ratingScale } from '$lib/library/rating.svelte';
import { words } from '$lib/design/testing.svelte';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	ratingScale.stars = 5;
});

function render(props: { rating: number | null; onpick: (rating: number | null) => void }) {
	host = document.createElement('div');
	document.body.append(host);
	mount(RatingChoices, { target: host, props });
	flushSync();
	return [...host.querySelectorAll<HTMLButtonElement>('.choice')];
}

describe('a row', () => {
	it('is one star and the number, not the whole scale drawn up to it', () => {
		ratingScale.stars = 10;
		const rows = render({ rating: null, onpick: vi.fn() });

		expect(rows.filter((row) => row.querySelector('.row'))).toHaveLength(10);
		for (const row of rows) {
			if (!row.querySelector('.row')) continue;
			expect(row.querySelectorAll('.icon')).toHaveLength(1);
		}
	});

	it('says which number it is', () => {
		const rows = render({ rating: null, onpick: vi.fn() });
		const said = rows.map((row) => words(row)).filter((text) => text !== '');

		expect(said.slice(0, 5)).toEqual(['5', '4', '3', '2', '1']);
	});
});

describe('what it hands back', () => {
	it('is the STORED number, not the one drawn', () => {
		const onpick = vi.fn();
		const rows = render({ rating: null, onpick });

		rows.find((row) => words(row) === '3')?.click();

		expect(onpick).toHaveBeenCalledWith(6);
	});

	it('is the number itself on a ten-star account', () => {
		ratingScale.stars = 10;
		const onpick = vi.fn();
		const rows = render({ rating: null, onpick });

		rows.find((row) => words(row) === '3')?.click();

		expect(onpick).toHaveBeenCalledWith(3);
	});

	it('is null for the row that takes a rating away, which is not a zero', () => {
		const onpick = vi.fn();
		const rows = render({ rating: 6, onpick });

		rows.find((row) => words(row) === 'No rating')?.click();

		expect(onpick).toHaveBeenCalledWith(null);
	});

	it('offers nothing to take away when there is no rating', () => {
		const rows = render({ rating: null, onpick: vi.fn() });

		expect(rows.map((row) => words(row))).not.toContain('No rating');
	});
});

describe('the line above the row that takes a rating away', () => {
	it('is drawn as its own element, not as an edge on the row', () => {
		render({ rating: 6, onpick: vi.fn() });

		expect(host.querySelectorAll('.separator')).toHaveLength(1);
		const clearing = [...host.querySelectorAll('.choice')].at(-1);
		expect(clearing?.textContent?.trim()).toBe('No rating');
		expect(clearing?.classList.contains('clear')).toBe(false);
	});

	it('is absent when there is nothing to take away', () => {
		render({ rating: null, onpick: vi.fn() });

		expect(host.querySelectorAll('.separator')).toHaveLength(0);
	});
});
