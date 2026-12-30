/*
 * A phone's wall, whose pages are one scroll: what is on screen is every file in order, and nothing
 * on screen moves when a page is joined, let go or read again.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { MOST_HELD } from './wall-joined.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { pageScroll } from '$lib/components/shell/page-scroll';
import { arrivals } from '$lib/library/changes.svelte';
import { LOOP_SOURCE, type RowSource } from '$lib/grid/grid.svelte';

const server = vi.hoisted(() => ({
	ids: [] as string[],
	failing: false,
	asked: [] as Record<string, unknown>[],
	/* Queries kept waiting, and what lets them be answered. */
	holds: null as ((query: Record<string, unknown>) => boolean) | null,
	until: Promise.resolve()
}));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse') }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path !== '/assets' && path !== '/loops') return {};
			const query = options?.query ?? {};
			server.asked.push(query);
			if (server.holds?.(query)) await server.until;
			if (server.failing) throw new Error('not answering');
			let offset = Number(query.offset ?? 0);
			if ('from' in query) {
				const found = server.ids.indexOf(String(query.from));
				offset = found === -1 ? Number(query.near ?? 0) : found;
			}
			if ('after' in query) offset = server.ids.indexOf(String(query.after)) + 1;
			const limit = Number(query.limit ?? 24);
			const items = server.ids.slice(offset, offset + limit).map((id) => {
				const [width, height] = [
					[16, 9],
					[9, 16],
					[4, 3],
					[1, 1]
				][Number(id.replace(/\D/g, '')) % 4];
				return { id, media_type: 'image', width, height, thumb: true, concealed: false };
			});
			return { items, total: server.ids.length, limit, offset, complete: true };
		}),
		post: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));
const replaced = vi.hoisted(() => [] as string[]);
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn((to: string) => void replaced.push(to))
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		get url() {
			return at.url;
		}
	}
}));

/* The screen: 400 by 640, the wall under a header 100 tall. jsdom lays nothing out. */
const HEADER = 100;
let TALL = 640;
const scrolled = new WeakMap<Element, number>();

const wallBox = () => host.querySelector<HTMLElement>('.wall');
const scroller = () => host.querySelector<HTMLElement>('.frame-body')!;
const wallHeight = () => parseFloat(wallBox()?.style.height ?? '0');

function define(name: string, get: (this: HTMLElement) => unknown, set?: (value: never) => void) {
	Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get, set });
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	define('clientWidth', () => 400);
	define('clientHeight', () => TALL);
	define('offsetTop', function (this: HTMLElement) {
		return this.classList.contains('wall') ? HEADER : 0;
	});
	/* Held to what there is to scroll, and its event a moment later, as a browser does. */
	Object.defineProperty(HTMLElement.prototype, 'scrollTop', {
		configurable: true,
		get(this: HTMLElement) {
			const most = Math.max(0, HEADER + wallHeight() - TALL);
			return Math.min(most, scrolled.get(this) ?? 0);
		},
		set(this: HTMLElement, to: number) {
			const was = this.scrollTop;
			scrolled.set(this, Math.max(0, to));
			scrolled.set(this, this.scrollTop);
			if (this.scrollTop !== was) queueMicrotask(() => this.dispatchEvent(new Event('scroll')));
		}
	});
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLElement
	) {
		const top = this.classList.contains('wall') ? HEADER - scroller().scrollTop : 0;
		return {
			top,
			bottom: top,
			left: 0,
			right: 400,
			width: 400,
			height: 0,
			x: 0,
			y: top
		} as DOMRect;
	});
	TALL = 640;
	phoneWidth.yes = true;
	at.url = new URL('http://localhost/browse');
	server.ids = Array.from({ length: 1500 }, (_unused, index) => `a${index}`);
	server.failing = false;
	server.asked = [];
	server.holds = null;
	replaced.length = 0;
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	phoneWidth.yes = phoneWidth.sideways = false;
	pageScroll.restore(0);
	vi.restoreAllMocks();
	vi.useRealTimers();
	for (const name of ['clientWidth', 'clientHeight', 'offsetTop', 'scrollTop'])
		delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
});

async function settle() {
	for (let round = 0; round < 16; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function wall(source?: RowSource, query: Record<string, string> = {}) {
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(AssetGrid, {
		target: host,
		props: { query, title: 'Files', empty: 'Nothing here', ...(source ? { source } : {}) }
	});
	await settle();
	await settle();
}

async function leave() {
	const kept = JSON.parse(JSON.stringify(pageScroll.capture())) as unknown;
	await unmount(mounted!);
	mounted = null;
	host.remove();
	return kept;
}

/** Every tile on screen and how far down it stands. */
function onScreen(): Map<string, number> {
	const found = new Map<string, number>();
	for (const tile of host.querySelectorAll<HTMLElement>('.placed')) {
		const y = Number(/translate3d\([^,]+, ([-\d.]+)px/.exec(tile.style.transform)?.[1]);
		const top = y + HEADER - scroller().scrollTop;
		if (top < TALL && top + parseFloat(tile.style.height) > 0)
			found.set(tile.dataset.tileId ?? '', top);
	}
	return found;
}

/** The screen holds files in order with no gap, edge to edge below the header. */
function whole() {
	const tiles = [...onScreen()];
	const numbers = tiles.map(([id]) => server.ids.indexOf(id));
	expect(numbers).toEqual(numbers.map((_unused, index) => numbers[0] + index));
	const last = numbers.at(-1);
	const tops = [...new Set(tiles.map(([, top]) => top))];
	expect(Math.min(...tops)).toBeLessThanOrEqual(Math.max(8, HEADER - scroller().scrollTop));
	if (last !== server.ids.length - 1) expect(Math.max(...tops) + 240).toBeGreaterThan(TALL);
	return numbers[0];
}

/** Scroll by this much, and hold every file on screen to having moved by that and no more. */
async function scrollBy(by: number) {
	const box = scroller();
	const was = box.scrollTop;
	box.scrollTop = was + by;
	const moved = box.scrollTop - was;
	const before = onScreen();
	box.dispatchEvent(new Event('scroll'));
	await settle();
	const after = onScreen();
	for (const [id, top] of before) expect([id, after.get(id)]).toEqual([id, top]);
	return moved;
}

const position = () =>
	[...host.querySelectorAll('.where .range, .where .of')].map((one) => one.textContent).join(' ');

vi.setConfig({ testTimeout: 60_000 });

describe('scrolling on', () => {
	it('joins each page under the last, moves nothing on screen, and lets go of the far ones', async () => {
		await wall();
		expect(whole()).toBe(0);
		expect(host.querySelector('[aria-label="Next page"]')).toBeNull();

		for (let step = 0; step < 36; step += 1) {
			await scrollBy(600);
			whole();
		}
		expect(whole()).toBeGreaterThan(MOST_HELD);
		expect(host.querySelectorAll('.placed').length).toBeLessThan(80);
		const pages = server.asked.filter((one) => 'after' in one);
		expect(pages.length).toBeGreaterThan(3);
		expect(position()).toMatch(/^[\d,]+ to [\d,]+ ?of 1,500 files$/);
	});

	it('goes back up to the first file the same way, with the header over it', async () => {
		await wall();
		for (let step = 0; step < 36; step += 1) await scrollBy(600);
		for (let step = 0; step < 60 && scroller().scrollTop > 0; step += 1) {
			await scrollBy(-600);
			whole();
		}
		expect(scroller().scrollTop).toBe(0);
		expect(onScreen().get('a0')).toBe(HEADER);
		expect(server.asked.some((one) => Number(one.offset) > 0)).toBe(true);
	});

	it('ends with the last file, and asks for nothing more', async () => {
		server.ids = server.ids.slice(0, 150);
		await wall();
		for (let step = 0; step < 40; step += 1) await scrollBy(400);
		expect(onScreen().has('a149')).toBe(true);
		const asked = server.asked.length;
		await scrollBy(-50);
		await scrollBy(50);
		expect(server.asked.length).toBe(asked);
	});

	it('goes on by position through a photo set, whose own order names no row', async () => {
		await wall(undefined, { photo_set: 'p1' });
		for (let step = 0; step < 12; step += 1) {
			await scrollBy(600);
			whole();
		}
		expect(whole()).toBeGreaterThan(30);
		expect(server.asked.some((one) => 'after' in one)).toBe(false);
		const places = server.asked.map((one) => Number(one.offset ?? 0));
		expect(new Set(places).size).toBe(places.length);
	});

	it('says a page could not be read, and reads it at a press', async () => {
		await wall();
		server.failing = true;
		for (let step = 0; step < 14; step += 1) await scrollBy(400);
		expect(host.textContent).toContain("Sift couldn't load the next files.");
		server.failing = false;
		[...host.querySelectorAll('button')]
			.find((one) => one.textContent?.includes('Try again'))!
			.click();
		await settle();
		expect(host.textContent).not.toContain("Sift couldn't load the next files.");
		await scrollBy(400);
		whole();
	});
});

describe('a place in the wall', () => {
	it('draws the scrubber while it is scrolled, and not before', async () => {
		await wall();
		expect(host.querySelector('.thumb')).toBeNull();
		await scrollBy(600);
		expect(host.querySelector('.thumb')).not.toBeNull();
	});

	async function jumpTo(position: number) {
		host.querySelector<HTMLElement>('.where')!.click();
		flushSync();
		const box = host.querySelector<HTMLInputElement>('.jump input')!;
		box.value = String(position);
		box.dispatchEvent(new Event('input', { bubbles: true }));
		box.dispatchEvent(new Event('change', { bubbles: true }));
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await settle();
		await settle();
	}

	/** Keep these queries waiting until the answer is let go. */
	function hold(which: (query: Record<string, unknown>) => boolean): () => Promise<void> {
		let release = () => {};
		server.until = new Promise((done) => (release = done));
		server.holds = which;
		return async () => {
			server.holds = null;
			release();
			await settle();
			await settle();
		};
	}

	it('drops a page still on its way for the place that was left', async () => {
		const answer = hold((query) => 'after' in query);
		await wall();
		for (let step = 0; step < 6; step += 1) await scrollBy(400);
		const late = server.asked.filter((one) => 'after' in one);
		expect(late).toHaveLength(1);

		server.holds = (query) => query === late[0];
		await jumpTo(901);
		expect(whole()).toBe(900);
		const before = onScreen();
		await answer();
		expect([...onScreen()]).toEqual([...before]);
		expect(whole()).toBe(900);
		for (let step = 0; step < 8; step += 1) {
			await scrollBy(600);
			whole();
		}
	});

	it('asks once for the page above where files deleted there leave only ones it holds', async () => {
		await wall();
		const above = (query: Record<string, unknown>) =>
			Number(query.offset) > 0 && Number(query.offset) < 900;
		const answer = hold(above);
		await jumpTo(901);
		const asked = () => server.asked.filter(above);
		expect(asked()).toHaveLength(1);
		const before = onScreen();

		server.ids = server.ids.slice(Number(asked()[0].limit));
		await answer();
		expect([...onScreen()]).toEqual([...before]);
		expect(asked()).toHaveLength(1);
	});

	it('is jumped to by its position, and scrolls on both ways from there', async () => {
		await wall();
		await jumpTo(901);
		expect(whole()).toBe(900);
		for (let step = 0; step < 14; step += 1) {
			await scrollBy(-600);
			whole();
		}
		expect(whole()).toBeLessThan(700);
		for (let step = 0; step < 27; step += 1) await scrollBy(600);
		expect(whole()).toBeGreaterThan(900);
	});

	it('is in the address once a scroll rests, and is where a step back lands', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
		await wall();
		for (let step = 0; step < 34; step += 1) await scrollBy(590);
		await vi.advanceTimersByTimeAsync(300);
		await settle();
		const first = whole();
		const to = new URL(replaced.at(-1)!, 'http://localhost');
		expect(server.ids.indexOf(to.searchParams.get('from')!)).toBe(first);
		expect(to.searchParams.get('near')).toBe(String(first));
		await scrollBy(37);
		const left = onScreen();
		const kept = await leave();
		vi.useRealTimers();

		at.url = to;
		pageScroll.restore(kept);
		await wall();
		await vi.waitFor(() => {
			flushSync();
			expect(onScreen().get(server.ids[first + 8])).toBe(left.get(server.ids[first + 8]));
		});
		await settle();
		whole();
		await scrollBy(-300);
		whole();
	});

	it('is kept on a wall whose list names no place in the address', async () => {
		await wall({ ...LOOP_SOURCE, anchored: false, captioned: false });
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
		for (let step = 0; step < 16; step += 1) await scrollBy(590);
		await vi.advanceTimersByTimeAsync(300);
		const first = whole();
		const kept = await leave();
		vi.useRealTimers();
		expect(replaced).toEqual([]);

		pageScroll.restore(kept);
		await wall({ ...LOOP_SOURCE, anchored: false, captioned: false });
		await vi.waitFor(async () => {
			await settle();
			expect(whole()).toBe(first);
		});
	});

	it('stays where it is while files are imported above it, which join as it is scrolled up', async () => {
		await wall();
		for (let step = 0; step < 16; step += 1) await scrollBy(590);
		const before = onScreen();
		server.ids = ['b1', 'b2', 'b3', ...server.ids];
		arrivals.changed();
		await settle();
		await settle();
		expect([...onScreen()]).toEqual([...before]);
		whole();
		for (let step = 0; step < 40 && scroller().scrollTop > 0; step += 1) await scrollBy(-590);
		expect(whole()).toBe(0);
		expect(host.querySelector('[data-tile-id="b1"]')).not.toBeNull();
	});

	it('at its start, shows files imported since as they are, but never under a touch', async () => {
		await wall();
		const tile = host.querySelector('[data-tile-id="a1"]')!;
		tile.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, buttons: 1 }));
		server.ids = ['b1', ...server.ids];
		arrivals.changed();
		await settle();
		await settle();
		expect(host.querySelector('[data-tile-id="b1"]')).toBeNull();
		window.dispatchEvent(new MouseEvent('pointerup'));
		await settle();
		await settle();
		expect(host.querySelector('[data-tile-id="b1"]')).not.toBeNull();
		expect(whole()).toBe(0);
	});

	it('is kept when the phone is turned on its side, into pages that are turned', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
		await wall();
		for (let step = 0; step < 16; step += 1) await scrollBy(590);
		await vi.advanceTimersByTimeAsync(300);
		const first = whole();
		phoneWidth.yes = false;
		await settle();
		await settle();
		expect(host.querySelector('[aria-label="Next page"]')).not.toBeNull();
		expect(host.querySelector('[data-tile-id]')?.getAttribute('data-tile-id')).toBe(
			server.ids[first]
		);
		phoneWidth.yes = true;
		await settle();
		await settle();
		expect(whole()).toBe(first);
	});
});

describe('a phone on its side', () => {
	/* The words of the press, without the glyph it ends in. */
	const said = () =>
		host
			.querySelector('.pager .where')
			?.textContent?.replace(/[\s\p{Co}]+/gu, ' ')
			.trim();

	it('names the first row where the header alone fills the screen, never no files', async () => {
		TALL = 98;
		phoneWidth.sideways = true;
		await wall();

		const first = [...host.querySelectorAll<HTMLElement>('.placed')].filter((tile) =>
			/, 0px, 0\)/.test(tile.style.transform)
		);
		expect(first.length).toBeGreaterThan(1);
		expect(said()).toBe(`1 to ${first.length} of 1,500 files`);
	});

	it('names the last row once the wall has gone by', async () => {
		server.ids = ['a1'];
		await wall();
		define('scrollTop', () => 5000);
		scroller().dispatchEvent(new Event('scroll'));
		await settle();

		expect(said()).toBe('1 to 1 of 1 file');
	});

	it('draws two rows to the screen', async () => {
		phoneWidth.sideways = true;
		await wall();
		const tall = parseFloat(host.querySelector<HTMLElement>('.placed')!.style.height);
		expect(tall).toBeGreaterThan(60);
		expect(tall).toBeLessThan(110);
	});
});
