/*
 * Play over a pick of the whole question: every pick in the wall's order, read past the page, each
 * marked whether it runs, and the pick kept while a file is open over the wall.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { MOST_SELECTED } from '$lib/grid/grid.svelte';

const LIBRARY = 1200;

const at = vi.hoisted(() => ({
	url: new URL('http://localhost/browse'),
	state: {} as Record<string, unknown>
}));
const opened = vi.hoisted(() => ({ calls: [] as unknown[][] }));

vi.mock('$lib/player/asset-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/asset-view')>()),
	openAsset: (...args: unknown[]) => void opened.calls.push(args)
}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets') {
				const query = options?.query ?? {};
				const offset = Number(query.offset ?? 0);
				const limit = Number(query.limit ?? 50);
				const count = Math.max(0, Math.min(limit, LIBRARY - offset));
				return {
					items: Array.from({ length: count }, (_, each) => ({
						id: `a${offset + each}`,
						/* Every third one a photograph, so the pick past the page carries both. */
						media_type: (offset + each) % 3 === 2 ? 'image' : 'video',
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
		post: vi.fn(async () => ({ changed: 0, skipped: 0, reason: null })),
		put: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {},
	isMissing: () => false
}));

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		get url() {
			return at.url;
		},
		get state() {
			return at.state;
		},
		route: { id: '/browse' },
		params: {}
	}
}));

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let unsize: (() => void) | null = null;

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

beforeEach(() => {
	opened.calls = [];
	at.state = {};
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

async function grid() {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AssetGrid, { target: host, props: { query: {}, title: 'Files', empty: 'None' } });
	await settle();
}

function barWords(): string {
	return (host.querySelector('.bar')?.textContent ?? '(no bar)')
		.replace(/[\uE000-\uF8FF]/g, '')
		.trim();
}

function barButton(words: string): HTMLButtonElement {
	const found = [...host.querySelectorAll('.bar button')].find((one) =>
		(one.textContent ?? '')
			.replace(/[\uE000-\uF8FF]/g, '')
			.trim()
			.startsWith(words)
	);
	if (!(found instanceof HTMLButtonElement)) throw new Error(`no ${words}: ${barWords()}`);
	return found;
}

function pickOne(): void {
	const drawn = [...host.querySelectorAll('.placed')] as HTMLElement[];
	expect(drawn.length).toBeGreaterThan(0);
	drawn[0].dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true })
	);
	flushSync();
}

vi.setConfig({ testTimeout: 30_000 });

describe('Play over the whole question', () => {
	it('opens the first pick with all of them in order, the stills past the page marked', async () => {
		await grid();
		pickOne();
		barButton('Select').click();
		await vi.waitFor(() => {
			flushSync();
			if (!barWords().includes(`${MOST_SELECTED.toLocaleString()} files selected`)) {
				throw new Error(barWords());
			}
		});
		barButton('Play').click();
		expect(opened.calls).toHaveLength(1);
		const [first, among] = opened.calls[0] as [string, { id: string; runs: boolean }[]];
		expect(first).toBe('a0');
		expect(among).toHaveLength(MOST_SELECTED);
		expect(among[MOST_SELECTED - 1]).toEqual({
			id: `a${MOST_SELECTED - 1}`,
			runs: (MOST_SELECTED - 1) % 3 !== 2
		});
		expect(among[MOST_SELECTED - 2]).toEqual({ id: `a${MOST_SELECTED - 2}`, runs: false });
		// The address holds the file alone, never the list: nothing here wrote one.
		expect(at.url.search).toBe('');
	});

	it('keeps the pick when Escape closes the file open over the wall', async () => {
		await grid();
		pickOne();
		expect(barWords()).toContain('1 file selected');
		expect(host.querySelectorAll('.tile.picked')).toHaveLength(1);
		at.state = { asset: 'a0' };
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		flushSync();
		await settle();
		expect(host.querySelectorAll('.tile.picked')).toHaveLength(1);
		at.state = {};
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		await vi.waitFor(() => {
			flushSync();
			if (host.querySelectorAll('.tile.picked').length > 0) throw new Error('still picked');
		});
	});
});
