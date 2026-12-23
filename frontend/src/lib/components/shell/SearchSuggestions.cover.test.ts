/* The list under a narrow search box is as wide as its rows, and kept inside the bar. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { searchBox, type Row } from '$lib/search/search.svelte';
import SearchSuggestions from './SearchSuggestions.svelte';

/* The bar runs from 60 to 1000 and pads its two ends by 10 and 20; the list is 400 wide. */
const BAR = { left: 60, width: 940 };
const WIDTH = 400;

let from = 100;
let watched: Element[] = [];
let resized: () => void = () => {};
let bar: HTMLElement;
let drawn: Record<string, unknown> | null = null;

const shift = () =>
	document.querySelector<HTMLElement>('.popover')!.style.getPropertyValue('--shift');

beforeEach(() => {
	watched = [];
	vi.stubGlobal(
		'ResizeObserver',
		class {
			told: () => void;
			constructor(told: () => void) {
				this.told = told;
			}
			observe(one: Element): void {
				if (!one.classList.contains('popover')) return;
				watched.push(one);
				resized = () => {
					this.told();
					flushSync();
				};
			}
			unobserve(): void {}
			disconnect(): void {
				watched = [];
			}
		}
	);
	/* The list is drawn where it stands plus whatever it has been moved by. */
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLElement
	) {
		if (this === bar) return new DOMRect(BAR.left, 0, BAR.width, 50);
		if (this.classList.contains('popover'))
			return new DOMRect(from + Number.parseFloat(shift()), 50, WIDTH, 300);
		return new DOMRect();
	});
	const rows: Row[] = [{ kind: 'text', query: 'marram' }];
	vi.spyOn(searchBox, 'rows', 'get').mockReturnValue(rows);
	bar = document.body.appendChild(document.createElement('header'));
	bar.style.paddingInlineStart = '10px';
	bar.style.paddingInlineEnd = '20px';
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

function draw(wide = true): void {
	drawn = mount(SearchSuggestions, {
		target: bar,
		props: {
			showing: true,
			typing: 'mar',
			leaves: () => false,
			onchoose: vi.fn(),
			onremoverecent: vi.fn(),
			onclearrecent: vi.fn(),
			wide
		}
	}) as Record<string, unknown>;
	flushSync();
}

describe('a list wider than its box', () => {
	it.each([
		['stays where it stands while it fits', 100, '0px'],
		['comes back from past the end of the bar', 700, '-120px'],
		['comes in from before its start', 40, '30px']
	])('%s', (_, stands, moved) => {
		from = stands;
		draw();
		resized();
		expect(shift()).toBe(moved);
	});

	it('is placed from where it stands, not from where it was last moved to', () => {
		from = 700;
		draw();
		resized();
		resized();
		expect(shift()).toBe('-120px');
		from = 100;
		resized();
		expect(shift()).toBe('0px');
	});

	it('follows the window, and stops once it is gone', () => {
		from = 100;
		draw();
		resized();
		from = 700;
		window.dispatchEvent(new Event('resize'));
		flushSync();
		expect(shift()).toBe('-120px');

		const list = document.querySelector<HTMLElement>('.popover')!;
		unmount(drawn!, { outro: false });
		drawn = null;
		expect(watched).toEqual([]);
		const measured = vi.mocked(HTMLElement.prototype.getBoundingClientRect);
		measured.mockClear();
		window.dispatchEvent(new Event('resize'));
		expect(measured.mock.contexts).not.toContain(list);
	});
});

it('a list as wide as its box is never moved', () => {
	from = 700;
	draw(false);
	expect(watched).toEqual([]);
	window.dispatchEvent(new Event('resize'));
	flushSync();
	expect(shift()).toBe('0px');
});
