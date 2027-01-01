import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { session } from '$lib/shell/session.svelte';
import { swapMode } from '$lib/swap/mode.svelte';

const LIBRARY = 12;

const asked = vi.hoisted(() => ({
	reads: [] as Record<string, unknown>[],
	favorited: [] as string[][]
}));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse') }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets' || path === '/loops') {
				const query = options?.query ?? {};
				asked.reads.push({ path, ...query });
				const offset = Number(query.offset ?? 0);
				const limit = Number(query.limit ?? 50);
				const count = Math.max(0, Math.min(limit, LIBRARY - offset));
				const mark = path === '/loops';
				return {
					items: Array.from({ length: count }, (_, each) => ({
						id: mark ? `m${offset + each}` : `a${offset + each}`,
						...(mark ? { asset_id: `a${offset + each}`, start_ms: 0, end_ms: 4000 } : {}),
						media_type: 'video',
						width: 1920,
						height: 1080,
						duration_ms: 4000,
						thumb: true,
						favorite: false,
						rating: 0,
						concealed: false,
						shared: false
					})),
					total: LIBRARY,
					limit,
					offset,
					complete: true
				};
			}
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			return {};
		}),
		post: vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
			if (path === '/assets/favorite') {
				asked.favorited.push((options?.body?.asset_ids ?? []) as string[]);
			}
			return { changed: 0, skipped: 0, reason: null };
		}),
		put: vi.fn(async () => undefined),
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
			return at.url;
		}
	}
}));

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function sized(width: number, height: number): () => void {
	const was = {
		w: Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientWidth'),
		h: Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientHeight')
	};
	Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
		configurable: true,
		get: () => width
	});
	Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
		configurable: true,
		get: () => height
	});
	return () => {
		if (was.w) Object.defineProperty(HTMLElement.prototype, 'clientWidth', was.w);
		if (was.h) Object.defineProperty(HTMLElement.prototype, 'clientHeight', was.h);
	};
}

let unsize: (() => void) | null = null;

beforeEach(() => {
	asked.reads = [];
	asked.favorited = [];
	unsize = sized(1200, 900);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	unsize?.();
	unsize = null;
});

async function settle() {
	flushSync();
	for (let turn = 0; turn < 6; turn += 1) await Promise.resolve();
	flushSync();
}

async function grid(extra: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here', ...extra }
	});
	await settle();
	asked.reads = [];
}

function tiles(): HTMLElement[] {
	return [...host.querySelectorAll('.placed')] as HTMLElement[];
}

afterEach(() => {
	swapMode.leave();
	session.viewer = undefined;
});

describe('a wall of files in swap mode', () => {
	it('picks the file a tile is a picture of, and a second press takes it out', async () => {
		session.viewer = { role: 'admin' } as typeof session.viewer;
		await grid();
		swapMode.enter();
		flushSync();
		const first = tiles()[0];
		expect(first, 'the wall drew no tiles at all').toBeDefined();

		first.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 }));
		flushSync();
		expect(swapMode.picks.map((one) => [one.kind, one.id])).toEqual([['asset', 'a0']]);
		expect(first.querySelector('.pick[data-purpose="swap"]')).not.toBeNull();
		const { goto } = await import('$app/navigation');
		expect(goto).not.toHaveBeenCalled();

		first.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 }));
		flushSync();
		expect(swapMode.picks).toEqual([]);
		expect(first.querySelector('.pick[data-purpose="swap"]')).toBeNull();
	});

	it('picks every file a drag crosses for the swap, and nothing for the wall', async () => {
		session.viewer = { role: 'admin' } as typeof session.viewer;
		await grid();
		swapMode.enter();
		flushSync();
		const drawnTiles = tiles().slice(0, 3);
		expect(drawnTiles).toHaveLength(3);
		document.elementFromPoint = (x: number) => drawnTiles[Math.floor(x / 100)] ?? null;
		vi.useFakeTimers();
		try {
			drawnTiles[0].dispatchEvent(
				new PointerEvent('pointerdown', { bubbles: true, button: 0, clientX: 50, clientY: 5 })
			);
			vi.advanceTimersByTime(400);
			window.dispatchEvent(new PointerEvent('pointermove', { clientX: 150, clientY: 5 }));
			window.dispatchEvent(new PointerEvent('pointermove', { clientX: 250, clientY: 5 }));
			window.dispatchEvent(new PointerEvent('pointerup'));
			drawnTiles[2].dispatchEvent(
				new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })
			);
			flushSync();
		} finally {
			vi.useRealTimers();
		}
		expect(swapMode.picks.map((one) => [one.kind, one.id])).toEqual([
			['asset', 'a0'],
			['asset', 'a1'],
			['asset', 'a2']
		]);
		expect(host.querySelector('[aria-pressed="true"]')).toBeNull();
	});

	it('offers the files picked before the mode started, each tile drawing one mark', async () => {
		session.viewer = { role: 'admin' } as typeof session.viewer;
		await grid();
		const [first, second] = tiles();
		for (const tile of [first, second])
			tile.dispatchEvent(
				new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true })
			);
		flushSync();
		expect(host.querySelectorAll('[aria-pressed="true"]')).toHaveLength(2);

		swapMode.enter();
		await settle();

		expect(swapMode.picks.map((one) => one.id)).toEqual(['a0', 'a1']);
		expect(host.querySelector('[aria-pressed="true"]')).toBeNull();
		for (const tile of [first, second]) {
			expect(tile.querySelector('.pick[data-purpose="swap"]')).not.toBeNull();
			expect(tile.querySelector('.ring')).toBeNull();
		}
	});

	it('picks every file on screen for the swap from Ctrl+A in the mode', async () => {
		session.viewer = { role: 'admin' } as typeof session.viewer;
		await grid();
		swapMode.enter();
		flushSync();
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', ctrlKey: true, bubbles: true }));
		await settle();

		expect(swapMode.picks.map((one) => one.id)).toEqual(tiles().map((_, at) => `a${at}`));
		expect(host.querySelector('[aria-pressed="true"]')).toBeNull();
	});

	it('offers nothing in the swap from a right-click in the mode', async () => {
		session.viewer = { role: 'admin' } as typeof session.viewer;
		await grid();
		swapMode.enter();
		flushSync();
		host
			.querySelector('[data-tile-id] [data-context-menu-trigger]')!
			.dispatchEvent(
				new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 9, clientY: 9 })
			);
		await vi.waitFor(() => expect(document.querySelector('[role="menu"]')).not.toBeNull());
		flushSync();
		expect(swapMode.picks).toEqual([]);
		expect(host.querySelector('[aria-pressed="true"]')).toBeNull();
	});

	it('draws no swap mark and picks nothing while the mode is off', async () => {
		session.viewer = { role: 'admin' } as typeof session.viewer;
		await grid();
		const first = tiles()[0];
		first.dispatchEvent(
			new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true })
		);
		flushSync();
		expect(swapMode.picks).toEqual([]);
		expect(host.querySelector('.pick[data-purpose="swap"]')).toBeNull();
	});
});
