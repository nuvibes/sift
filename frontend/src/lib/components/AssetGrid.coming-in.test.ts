/*
 * Files coming into a wall of pages by themselves: when they wait, what stays where it is, and what
 * a long import costs. The screen is 1200 by 900 and jsdom lays nothing out, so the boxes are stood in for.
 */
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { arrivals, asTheFeed, filesGone, libraryChanges } from '$lib/library/changes.svelte';
import { dialogs } from '$lib/tips/dialogs.svelte';

const server = vi.hoisted(() => ({
	ids: [] as string[],
	reads: [] as Record<string, unknown>[],
	layouts: 0,
	hold: null as Promise<void> | null,
	release: () => {}
}));
const at = vi.hoisted(() => ({
	url: new URL('http://localhost/browse'),
	viewer: null as Map<string, string> | null
}));

vi.mock('$lib/grid/justify', async (original) => {
	const real = await original<typeof import('$lib/grid/justify')>();
	const wallOf: typeof real.wallOf = (...given) => {
		server.layouts += 1;
		return real.wallOf(...given);
	};
	return { ...real, wallOf };
});
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path !== '/assets') return {};
			const query = options?.query ?? {};
			server.reads.push(query);
			let offset = Number(query.offset ?? 0);
			if ('from' in query) offset = Math.max(0, server.ids.indexOf(String(query.from)));
			if ('after' in query) offset = server.ids.indexOf(String(query.after)) + 1;
			const limit = Number(query.limit ?? 24);
			if (server.hold) await server.hold;
			const items = server.ids.slice(offset, offset + limit).map((id) => {
				// No two rows alike, or a wall laid wrongly falls back into step.
				const n = Number(id.replace(/\D/g, ''));
				const [width, height] = [60 + ((n * n * 31 + n * 17) % 113), 100];
				return { id, media_type: 'image', width, height, thumb: true, concealed: false };
			});
			return { items, total: server.ids.length, limit, offset, complete: true };
		}),
		post: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', async () => {
	const { SvelteMap } = await import('svelte/reactivity');
	const viewer = (at.viewer = new SvelteMap<string, string>());
	return {
		navigating: {
			to: null,
			from: null,
			type: null,
			complete: null,
			delta: null,
			willUnload: false
		},
		page: {
			state: {
				get asset() {
					return viewer.get('asset');
				}
			},
			get url() {
				return at.url;
			}
		}
	};
});

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.useFakeTimers();
	const define = (name: string, value: number) =>
		Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get: () => value });
	define('clientWidth', 1200);
	define('clientHeight', 900);
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLElement
	) {
		const top = this.classList.contains('wall') ? -scroller().scrollTop : 0;
		return { top, bottom: top, left: 0, right: 0, width: 0, height: 0, x: 0, y: top } as DOMRect;
	});
	// The browser's own observer, for which every tile it watches is on screen.
	vi.stubGlobal(
		'IntersectionObserver',
		class {
			constructor(private tell: IntersectionObserverCallback) {}
			observe(target: Element) {
				const seen = { target, isIntersecting: true, intersectionRatio: 1 };
				this.tell([seen as IntersectionObserverEntry], this as unknown as IntersectionObserver);
			}
			unobserve() {}
			disconnect() {}
		}
	);
	server.ids = Array.from({ length: 1000 }, (_unused, index) => `a${index}`);
	server.reads = [];
	server.hold = null;
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	at.viewer?.clear();
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	vi.useRealTimers();
	for (const name of ['clientWidth', 'clientHeight'])
		delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
});

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function wall() {
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here' }
	});
	await settle();
}

let imported = 0;
function imports(count: number) {
	const fresh = Array.from({ length: count }, () => `n${(imported += 1)}`).reverse();
	server.ids = [...fresh, ...server.ids];
	asTheFeed(() => arrivals.changed());
}

const tile = (id: string) => host.querySelector<HTMLElement>(`[data-tile-id="${id}"]`);
const scroller = () => host.querySelector<HTMLElement>('.frame-body')!;
const said = () => host.querySelector('.unseen[role="status"]')?.textContent?.trim();
const pager = () =>
	host.querySelector('nav.pager .where')?.textContent?.replace(/\s+/g, ' ').trim();

/** Past the window a read holds the next one back for. */
async function later() {
	await vi.advanceTimersByTimeAsync(11_000);
	await settle();
}

function placeOf(element: Element): [number, number] {
	const found = /translate3d\(([-\d.]+)px, ([-\d.]+)px/.exec(
		(element as HTMLElement).style.transform
	);
	return [Number(found?.[1]), Number(found?.[2])];
}

/** The tiles on screen, each with its element and where on the screen it is seen. */
function onScreen() {
	const seen = new Map<string, { element: Element; x: number; y: number }>();
	for (const element of host.querySelectorAll<HTMLElement>('.placed')) {
		const [x, down] = placeOf(element);
		const y = down - scroller().scrollTop;
		if (y < 900 && y + parseFloat(element.style.height) > 0)
			seen.set(element.dataset.tileId ?? '', { element, x, y });
	}
	return seen;
}

/** Every tile seen before is the same element, seen in the same place. */
function stayed(before: ReturnType<typeof onScreen>) {
	const now = onScreen();
	expect(before.size).toBeGreaterThan(5);
	for (const [id, was] of before) {
		expect([id, now.get(id)?.x, now.get(id)?.y]).toEqual([id, was.x, was.y]);
		expect(now.get(id)?.element, `${id} was built again`).toBe(was.element);
	}
}

async function scrollTo(y: number) {
	const most = parseFloat(host.querySelector<HTMLElement>('.wall')!.style.height) - 900;
	scroller().scrollTop = Math.min(y, most);
	scroller().dispatchEvent(new Event('scroll'));
	await settle();
}

async function press(label: string) {
	host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!.click();
	await settle();
	await settle();
}

const drawn = () =>
	[...host.querySelectorAll('.placed')].map((one) => one.getAttribute('data-tile-id'));

vi.setConfig({ testTimeout: 30_000 });

describe('at the top of the wall', () => {
	it('one file comes in with nothing pressed, and only the first row is laid again', async () => {
		await wall();
		const before = onScreen();
		const first = [...before].filter(([, one]) => one.y === 0).map(([id]) => id);
		imports(1);
		await settle();

		const newest = tile(server.ids[0]);
		expect(newest, 'the file waited for a press').not.toBeNull();
		expect(placeOf(newest!)).toEqual([0, 0]);
		expect(scroller().scrollTop).toBe(0);
		for (const [id, was] of before) {
			expect(tile(id), `${id} was built again`).toBe(was.element);
			if (!first.includes(id)) expect(placeOf(tile(id)!)[0], `${id} changed place`).toBe(was.x);
		}
		expect(host.querySelectorAll('.came-in')).toHaveLength(1);
		expect(newest!.classList.contains('came-in')).toBe(true);
	});

	it('is said once for a batch, not once for each tile', async () => {
		await wall();
		expect(said()).toBe('');
		imports(12);
		await settle();
		expect(said()).toBe('12 files added');
		expect(host.querySelectorAll('.unseen[role="status"]')).toHaveLength(1);
	});

	it('says nothing of files that stayed, a delete of them refused', async () => {
		await wall();
		filesGone.left(['a1', 'a2']);
		await settle();
		expect(tile('a1')).toBeNull();
		asTheFeed(() => libraryChanges.changed());
		await settle();
		expect(tile('a1'), 'the refused file never came back').not.toBeNull();
		expect(said(), 'a file that stayed was called new').toBe('');
	});

	it('says nothing of files put back, a move of them undone', async () => {
		await wall();
		const all = server.ids;
		server.ids = all.filter((id) => !['a0', 'a1', 'a2'].includes(id));
		asTheFeed(() => libraryChanges.taken());
		await later();
		expect(tile('a1')).toBeNull();
		server.ids = all;
		asTheFeed(() => libraryChanges.changed());
		await later();
		expect(tile('a1'), 'the undone file never came back').not.toBeNull();
		expect(said(), 'a file put back was called new').toBe('');
	});

	it('says nothing of a whole wall put back', async () => {
		server.ids = ['a1', 'a2', 'a3'];
		await wall();
		filesGone.left(server.ids);
		await settle();
		expect(drawn()).toEqual([]);
		asTheFeed(() => libraryChanges.changed());
		await settle();
		expect(drawn()).toHaveLength(3);
		expect(said()).toBe('');
	});

	it('counts the new files alone where others come back with them', async () => {
		await wall();
		filesGone.left(['a1', 'a2']);
		await settle();
		imports(2);
		await settle();
		expect(tile('a1')).not.toBeNull();
		expect(said()).toBe('2 files added');
	});

	it('rises into place, and is still where motion is reduced', () => {
		const style = readFileSync('src/lib/components/AssetGrid.svelte', 'utf8').split('<style>')[1];
		expect(style).toMatch(/\.came-in \{\s*animation: rise var\(--dur-fast\) var\(--ease\);/);
		expect(style).toMatch(/\[data-motion='reduce'\]\) \.came-in \{\s*animation: none;/);
	});

	it('takes a file that only moved up, and leaves nothing to press', async () => {
		await wall();
		server.ids = ['a700', ...server.ids.filter((id) => id !== 'a700')];
		asTheFeed(() => libraryChanges.changed());
		await settle();
		expect(drawn()[0] === 'a700' || placeOf(tile('a700')!)[1] === 0).toBe(true);
		const labels = [...host.querySelectorAll('button')].map((one) => one.textContent ?? '');
		expect(labels.filter((one) => /\d\s+(new|moved)\b/.test(one))).toEqual([]);
	});

	it('keeps a page its own size however many come in', async () => {
		await wall();
		const size = () => pager()?.match(/^1-(\d+) /)?.[1];
		const was = Number(size());
		for (let batch = 0; batch < 6; batch += 1) {
			imports(7);
			await later();
		}
		expect(Math.abs(Number(size()) - was)).toBeLessThan(10);
	});
});

describe('while something is under way on the wall', () => {
	const pointer = (type: string, on: EventTarget) =>
		on.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, buttons: 1 }));
	let close = () => {};
	const under: [string, () => void, () => void][] = [
		['a press', () => pointer('pointerdown', tile('a1')!), () => pointer('pointerup', window)],
		[
			'a drag',
			() => {
				pointer('pointerdown', tile('a1')!);
				pointer('dragstart', tile('a1')!);
				pointer('pointercancel', window);
			},
			() => pointer('dragend', window)
		],
		[
			'a menu',
			() => pointer('contextmenu', tile('a1')!.querySelector('.tile-frame')!),
			() =>
				document.dispatchEvent(
					new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
				)
		],
		['a dialog', () => (close = dialogs.opened(host)), () => close()],
		['the viewer', () => at.viewer!.set('asset', 'a1'), () => at.viewer!.clear()]
	];

	it.each(under)(
		'nothing comes in during %s, and it does by itself after',
		async (_what, begin, end) => {
			await wall();
			begin();
			await settle();
			const before = [...host.querySelectorAll('.placed')].map(
				(one) => [one, placeOf(one)] as const
			);
			imports(3);
			await settle();
			await later();
			expect(tile(server.ids[0]), 'a tile was put in under it').toBeNull();
			for (const [element, place] of before) expect(placeOf(element)).toEqual(place);

			end();
			await settle();
			await settle();
			expect(tile(server.ids[0]), 'what waited never came in').not.toBeNull();
		}
	);

	it('an answer that lands after the press began waits too', async () => {
		await wall();
		server.hold = new Promise((done) => (server.release = done));
		imports(1);
		await settle();
		pointer('pointerdown', tile('a1')!);
		server.hold = null;
		server.release();
		await settle();
		expect(tile(server.ids[0]), 'the answer moved the tile being pressed').toBeNull();
		pointer('pointerup', window);
		await settle();
		await settle();
		expect(tile(server.ids[0])).not.toBeNull();
	});

	it('a file deleted elsewhere still leaves, and one taken away brings the page in whole', async () => {
		await wall();
		pointer('pointerdown', tile('a1')!);
		server.ids = server.ids.filter((id) => id !== 'a3');
		imports(1);
		await settle();
		expect(tile('a3'), 'a deleted file stayed for the length of the press').toBeNull();
		expect(tile(server.ids[0])).toBeNull();

		asTheFeed(() => libraryChanges.taken());
		await settle();
		expect(tile(server.ids[0]), 'a read for something taken waited').not.toBeNull();
	});
});

describe('further down the page', () => {
	it('nothing on screen moves, and the files before it come in as the top nears', async () => {
		await wall();
		await scrollTo(2600);
		const deep = onScreen();
		imports(30);
		await settle();
		stayed(deep);
		expect(pager()).toMatch(/^31-/);
		expect(tile(server.ids[0])).toBeNull();

		await scrollTo(1100);
		// What was on screen as the answer landed is where it was, thirty files further down.
		expect(scroller().scrollTop).toBeGreaterThan(1100);
		expect(pager()).toMatch(/^1-/);

		await scrollTo(0);
		expect(placeOf(tile(server.ids[0])!)).toEqual([0, 0]);
	});

	it('the rows being read keep their place and their elements as files join over them', async () => {
		await wall();
		await scrollTo(2600);
		imports(30);
		await settle();
		server.hold = new Promise((done) => (server.release = done));
		await scrollTo(1100);
		const before = onScreen();
		server.hold = null;
		server.release();
		await settle();
		expect(pager()).toMatch(/^1-/);
		stayed(before);
	});
});

describe('a later page', () => {
	it('keeps its files through a long import, while the pager says where they now stand', async () => {
		await wall();
		await press('Next page');
		const before = onScreen();
		const [from] = pager()!.match(/^\d+/)!;
		for (let batch = 0; batch < 10; batch += 1) {
			imports(50);
			await later();
			stayed(before);
		}
		expect(pager()).toMatch(new RegExp(`^${Number(from) + 500}-`));
		expect(pager()).toContain('of 1,500 files');
		await press('Go to the first page');
		expect(tile(server.ids[0])).not.toBeNull();
	});

	it('goes back to a first page that holds what was imported since', async () => {
		await wall();
		await press('Next page');
		imports(5);
		await later();
		await press('Previous page');
		expect(tile(server.ids[0])).not.toBeNull();
		expect(pager()).toMatch(/^1-/);
	});
});

describe('files that are picked', () => {
	const ctrl = (id: string) =>
		tile(id)!
			.querySelector('.tile-frame')!
			.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
	const count = () => host.querySelector('.bar .count')?.textContent ?? '';

	it('stay picked as others come in, the last on the page included', async () => {
		await wall();
		await scrollTo(100_000);
		const last = Number(pager()!.match(/-(\d+)/)![1]) - 1;
		await scrollTo(100_000);
		ctrl(`a${last}`);
		await scrollTo(0);
		ctrl('a1');
		await settle();
		expect(count()).toContain('2');
		for (let batch = 0; batch < 3; batch += 1) {
			imports(20);
			await later();
		}
		expect(tile(server.ids[0]), 'nothing came in beside a pick').not.toBeNull();
		expect(count(), 'a picked file was dropped').toContain('2');
	});

	it('hold back what would push them off, until they are let go', async () => {
		await wall();
		ctrl('a1');
		await settle();
		imports(900);
		await settle();
		await later();
		expect(tile('a1'), 'the picked file left the page').not.toBeNull();
		expect(tile(server.ids[0])).toBeNull();
		const reads = server.reads.length;
		await vi.advanceTimersByTimeAsync(5000);
		expect(server.reads.length, 'it was asked for again and again').toBe(reads);

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		await settle();
		await settle();
		expect(tile(server.ids[0]), 'letting go never let them in').not.toBeNull();
	});
});

describe('a long import', () => {
	it('is read and laid out in batches, never once for each file', async () => {
		await wall();
		await vi.advanceTimersByTimeAsync(20_000);
		server.reads = [];
		server.layouts = 0;
		for (let file = 0; file < 500; file += 1) {
			imports(1);
			await settle();
			await vi.advanceTimersByTimeAsync(200);
		}
		await later();
		// A hundred seconds of it, read once in each ten.
		expect(server.reads.length).toBeLessThanOrEqual(12);
		expect(server.layouts).toBeLessThanOrEqual(12);
		expect(tile(server.ids[0]), 'the newest file never came in').not.toBeNull();
	});
});
