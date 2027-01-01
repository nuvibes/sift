import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { screenBar } from '$lib/components/shell/screen-bar.svelte';
import { gridSort } from '$lib/grid/sort-state.svelte';
import { TILE_ID } from '$lib/components/common/tile-gesture.svelte';

const library = vi.hoisted(() => ({ items: [] as Record<string, unknown>[] }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets') {
				const asked = options?.query ?? {};
				const all = asked.sort === 'oldest' ? [...library.items].reverse() : library.items;
				const offset = Number(asked.offset ?? 0);
				const limit = Number(asked.limit ?? all.length);
				return {
					items: all.slice(offset, offset + limit),
					total: all.length,
					limit,
					offset,
					complete: true
				};
			}
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			return {};
		}),
		post: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		get url() {
			return new URL('http://localhost/browse');
		}
	}
}));

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function files(count: number) {
	return Array.from({ length: count }, (_, index) => ({
		id: `f${String(index).padStart(4, '0')}`,
		media_type: 'image',
		thumb: true,
		favorite: false,
		rating: 0,
		concealed: false,
		shared: false,
		width: 1000,
		height: 1000
	}));
}

beforeEach(() => {
	Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
		configurable: true,
		get: () => 1200
	});
	Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
		configurable: true,
		get: () => 900
	});
	gridSort.set('newest');
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host?.remove();
	library.items = [];
	gridSort.set('newest');
});

async function settle() {
	for (let tick = 0; tick < 6; tick += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function wall() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here' }
	});
	await settle();
	await settle();
}

function tileCount(): number {
	return host.querySelectorAll(`[${TILE_ID}]`).length;
}

function tops(): number[] {
	return [...host.querySelectorAll<HTMLElement>(`[${TILE_ID}]`)].map((one) =>
		Number(/translate3d\([^,]+,\s*([\d.]+)px/.exec(one.style.transform)?.[1] ?? NaN)
	);
}

function added(records: MutationRecord[]): number {
	let count = 0;
	for (const record of records) {
		for (const node of record.addedNodes) {
			count += 1;
			const walker = document.createTreeWalker(node, NodeFilter.SHOW_ALL);
			while (walker.nextNode()) count += 1;
		}
	}
	return count;
}

function pageSize(): number {
	const said = /1\s*[-\u2013]\s*([\d,]+)\s+of/.exec(host.textContent ?? '');
	return Number((said?.[1] ?? '0').replace(/,/g, ''));
}

describe('a page of the wall', () => {
	it('mounts the tiles near the screen, not the whole page', async () => {
		library.items = files(600);
		await wall();

		const page = pageSize();
		const wallBox = host.querySelector('.wall') as HTMLElement;
		const height = parseFloat(wallBox.style.height);
		expect(height, 'the page is not several screenfuls, so this proves nothing').toBeGreaterThan(
			3 * 900
		);
		expect(page, 'the pager never said the page size').toBeGreaterThan(100);
		expect(Math.max(...tops())).toBeLessThanOrEqual(900 * 1.5);
		expect(tileCount()).toBeLessThan(page / 2);
		expect(tileCount()).toBeGreaterThan(0);
	});

	it('mounts the tiles somebody scrolls to', async () => {
		library.items = files(600);
		await wall();
		const wallBox = host.querySelector('.wall') as HTMLElement;
		const scroller = wallBox.closest('.frame-body') ?? wallBox.parentElement?.parentElement;
		expect(scroller, 'no scrolling box was found').toBeTruthy();

		wallBox.getBoundingClientRect = () => ({ top: -2000 }) as DOMRect;
		let box: Element | null = wallBox.parentElement;
		while (box) {
			box.dispatchEvent(new Event('scroll'));
			box = box.parentElement;
		}
		await settle();

		const now = tops();
		expect(Math.min(...now), 'the tiles scrolled past are still mounted').toBeGreaterThan(1000);
		expect(
			now.some((top) => top >= 2000 && top <= 2900),
			'nothing on the screen scrolled to was mounted'
		).toBe(true);
	});

	it('builds a screenful or two of tiles for a new order, not the page', async () => {
		library.items = files(600);
		await wall();
		const page = pageSize();

		let built = 0;
		const watch = new MutationObserver((records) => (built += added(records)));
		watch.observe(host, { childList: true, subtree: true });
		screenBar.tools.onSort?.('oldest');
		await settle();
		await settle();
		built += added(watch.takeRecords());
		watch.disconnect();

		expect(host.querySelector(`[${TILE_ID}="f0599"]`), 'the new order never landed').not.toBeNull();
		const perTile = built / tileCount();
		expect(perTile, 'the measure counted nothing').toBeGreaterThan(10);
		expect(built).toBeLessThan((page * perTile) / 2);
	});
});
