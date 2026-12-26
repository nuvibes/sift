/* What the filter bar's panels hold while they close, and what the phone's sheet offers. */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import BarDrawers from './BarDrawers.svelte';
import drawersSource from './BarDrawers.svelte?raw';
import suggestionsSource from './SearchSuggestions.svelte?raw';
import Separator from '$lib/components/common/Separator.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import { FILTERS_PANEL, screenBar, type SortChoice } from './screen-bar.svelte';

/** The length of the close, after which what was shown lets go. */
const CLOSED = 220;

const facets = createRawSnippet(() => ({ render: () => '<p class="facets">the facets</p>' }));
const onsort = vi.fn();

const given = () => ({
	showing: null as string | null,
	panel: null as { content: never } | null,
	facets,
	filterable: true,
	sheetOpen: false,
	orders: [] as SortChoice[],
	order: undefined as string | undefined,
	onsort
});

let drawn: Record<string, unknown> | null = null;
let props: ReturnType<typeof given>;
let resized: ((height?: number) => void) | null = null;

beforeEach(() => {
	vi.useFakeTimers();
	onsort.mockReset();
	/* jsdom has no pointer capture, and the primitive releases it on the way down. */
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, {
				value: () => false,
				writable: true,
				configurable: true
			});
		}
	}
	/* jsdom lays nothing out, so the slot's size is told to whoever watches it. */
	vi.stubGlobal(
		'ResizeObserver',
		class {
			private told: ResizeObserverCallback;
			constructor(told: ResizeObserverCallback) {
				this.told = told;
			}
			observe(target: Element): void {
				if (!target.classList.contains('panel-slot')) return;
				resized = (height) => {
					const size = height === undefined ? [] : [{ blockSize: height, inlineSize: 300 }];
					this.told(
						[{ target, borderBoxSize: size } as unknown as ResizeObserverEntry],
						this as unknown as ResizeObserver
					);
					flushSync();
				};
			}
			unobserve(): void {}
			disconnect(): void {
				resized = null;
			}
		}
	);
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	screenBar.drafting(false);
	screenBar.leaving();
	screenBar.close();
	phoneWidth.yes = false;
	vi.useRealTimers();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

function draw(more: Partial<ReturnType<typeof given>> = {}): void {
	props = reactiveProps({ ...given(), ...more });
	drawn = mount(BarDrawers, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
}

function set(more: Partial<ReturnType<typeof given>>): void {
	Object.assign(props, more);
	flushSync();
}

function pass(ms: number): void {
	vi.advanceTimersByTime(ms);
	flushSync();
}

const slot = () => document.querySelector<HTMLElement>('.panel-slot')!;
const drawer = () => slot().closest<HTMLElement>('.drawer')!;
const facetsIn = (box: Element | null) => box?.querySelector('.facets') ?? null;

describe('the drawer under the bar', () => {
	it('holds the facets for the length of its close, then lets go of them', () => {
		draw({ showing: FILTERS_PANEL });
		expect(drawer().getAttribute('aria-hidden')).toBe('false');
		expect(facetsIn(slot())).not.toBeNull();

		set({ showing: null });
		expect(drawer().getAttribute('aria-hidden')).toBe('true');
		pass(CLOSED - 1);
		expect(facetsIn(slot()), 'the facets left while they were still going').not.toBeNull();
		pass(1);
		expect(facetsIn(slot())).toBeNull();
	});

	it('keeps the facets when it is opened again before it has shut', () => {
		draw({ showing: FILTERS_PANEL });
		set({ showing: null });
		pass(CLOSED - 20);
		set({ showing: FILTERS_PANEL });
		pass(CLOSED * 2);
		expect(facetsIn(slot())).not.toBeNull();
	});

	it("draws a screen's own panel instead of the facets", () => {
		draw({ showing: 'layouts', panel: { content: Separator as never } });
		expect(slot().childElementCount).toBe(1);
		expect(slot().querySelector('.separator, [role="separator"], hr')).not.toBeNull();
		expect(facetsIn(slot())).toBeNull();
	});

	it('stays open under the pointer and shuts once the pointer has gone', () => {
		screenBar.showByHover(FILTERS_PANEL);
		draw({ showing: FILTERS_PANEL });
		drawer().dispatchEvent(new MouseEvent('mouseleave'));
		pass(100);
		drawer().dispatchEvent(new MouseEvent('mouseenter'));
		pass(5000);
		expect(screenBar.open).toBe(FILTERS_PANEL);

		drawer().dispatchEvent(new MouseEvent('mouseleave'));
		pass(5000);
		expect(screenBar.open).toBeNull();
	});
});

describe('the height of the drawer', () => {
	it('is held at its tallest while something in it is being written, and let go after', () => {
		const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(240);
		draw({ showing: FILTERS_PANEL });
		resized?.(400);
		expect(slot().style.minBlockSize, 'held with nothing being written').toBe('');

		screenBar.drafting(true);
		flushSync();
		expect(slot().style.minBlockSize).toBe('240px');
		resized?.(320);
		expect(slot().style.minBlockSize).toBe('320px');
		resized?.(180);
		expect(slot().style.minBlockSize, 'it shrank under the pointer').toBe('320px');

		/* A browser that reports no box is measured instead. */
		height.mockReturnValue(360);
		resized?.();
		expect(slot().style.minBlockSize).toBe('360px');

		screenBar.drafting(false);
		flushSync();
		expect(slot().style.minBlockSize).toBe('');
	});
});

describe("the phone's sheet", () => {
	const sheet = () => document.querySelector<HTMLElement>('aside[aria-label="Filter and sort"]');
	const ORDERS: SortChoice[] = [
		{ value: 'newest', label: 'Newest' },
		{ value: 'shuffle', label: 'Shuffle again', action: true },
		{ value: 'largest', label: 'Largest' }
	];

	beforeEach(() => {
		phoneWidth.yes = true;
	});

	function press(label: string): void {
		pressWithMouse(sheet()?.querySelector('.ui-select'));
		flushSync();
		const row = [...document.querySelectorAll('.ui-select-item')].find(
			(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === label
		);
		if (!row) throw new Error(`no order called ${label}`);
		pressWithMouse(row);
		flushSync();
	}

	it('is not there on a wide window', () => {
		phoneWidth.yes = false;
		draw({ sheetOpen: true, orders: ORDERS });
		expect(sheet()).toBeNull();
	});

	it('hands on the order chosen, and one that is a press rather than an answer', () => {
		draw({ sheetOpen: true, orders: ORDERS, order: 'newest' });
		expect(sheet()?.querySelector('.ui-select-value')?.textContent).toContain('Newest');
		press('Largest');
		expect(onsort).toHaveBeenLastCalledWith('largest');
		press('Shuffle again');
		expect(onsort).toHaveBeenLastCalledWith('shuffle');
		expect(onsort).toHaveBeenCalledTimes(2);
	});

	it('offers only what the screen has', () => {
		draw({ sheetOpen: true, orders: ORDERS, order: 'newest', filterable: false });
		expect(sheet()?.querySelector('.ui-select')).not.toBeNull();
		expect(facetsIn(sheet())).toBeNull();

		set({ orders: [], filterable: true });
		expect(sheet()?.querySelector('.ui-select')).toBeNull();
		expect(facetsIn(sheet())).not.toBeNull();
	});

	it('keeps the facets while it slides away, and through being opened again', () => {
		draw({ sheetOpen: true });
		set({ sheetOpen: false });
		pass(CLOSED - 20);
		expect(facetsIn(sheet())).not.toBeNull();

		set({ sheetOpen: true });
		pass(CLOSED * 2);
		set({ sheetOpen: false });
		pass(CLOSED - 20);
		expect(facetsIn(sheet()), 'the first close still counted').not.toBeNull();
		pass(20);
		expect(facetsIn(sheet())).toBeNull();
	});

	it('asks the bar to shut it when Escape is pressed', () => {
		screenBar.show('filter-and-sort');
		draw({ sheetOpen: true });
		document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		expect(screenBar.open).toBeNull();
	});
});

it('opens under the search suggestions and over a floating bar', () => {
	const appCss = readFileSync(resolve('src/app.css'), 'utf8');
	const layerOf = (source: string) => source.match(/z-index: var\((--z-[a-z-]+)\)/)?.[1];
	const rank = (token: string | undefined) =>
		Number(appCss.match(new RegExp(`${token}: (\\d+);`))?.[1]);

	const panel = rank(layerOf(drawersSource));
	expect(panel).toBeLessThan(rank(layerOf(suggestionsSource)));
	expect(panel).toBeGreaterThan(rank('--z-bar'));
});
