/*
 * Open in Theater on the Loops wall: the picked Loops are handed, each its own, where the files
 * they are cut from would have been one file twice.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { LOOP_SOURCE } from '$lib/grid/grid.svelte';
import { handedFiles, handedLoops } from '$lib/theater/plays';
import { showing } from '$lib/theater/wall.svelte';

const at = vi.hoisted(() => ({ url: new URL('http://localhost/loops') }));
const navigation = vi.hoisted(() => ({ goto: vi.fn(), replaceState: vi.fn(), pushState: vi.fn() }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) => {
			if (path === '/assets' || path === '/loops') {
				const mark = path === '/loops';
				/* Two Loops of one video, then one of another: on this wall a row is not a file. */
				const rows = [
					{ id: mark ? 'm0' : 'a0', asset_id: 'a0', start_ms: 0, end_ms: 4000 },
					{ id: mark ? 'm1' : 'a1', asset_id: 'a0', start_ms: 5000, end_ms: 9000 },
					{ id: mark ? 'm2' : 'a2', asset_id: 'a2', start_ms: 0, end_ms: 4000 }
				];
				return {
					items: rows.map((row) => ({
						...(mark ? row : { id: row.id }),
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
					total: rows.length,
					limit: 50,
					offset: 0,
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

vi.mock('$app/navigation', () => navigation);
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		get url() {
			return at.url;
		},
		state: {},
		route: { id: '/loops' },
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

let hand: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
	unsize = sized(1200, 900);
	navigation.goto.mockClear();
	hand = vi.spyOn(showing, 'hand').mockImplementation(() => {});
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	unsize?.();
	unsize = null;
	hand.mockRestore();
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
		props: { query: {}, title: 'Loops', empty: 'None', ...extra }
	});
	await settle();
}

function words(node: Element): string {
	return (node.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
}

function pick(count: number): void {
	const drawn = [...host.querySelectorAll('.placed')] as HTMLElement[];
	expect(drawn.length).toBeGreaterThanOrEqual(count);
	for (const tile of drawn.slice(0, count)) {
		tile.dispatchEvent(
			new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true })
		);
		flushSync();
	}
}

/* Open in Theater is behind the bar's dots (`VerbMore` names them "More for ..."), which open on
   pointerdown. */
async function pressOpenInTheater(): Promise<void> {
	const door = [...document.querySelectorAll('.bar button')].find((one) =>
		(one.getAttribute('aria-label') ?? '').startsWith('More for ')
	);
	if (!(door instanceof HTMLButtonElement)) throw new Error('the bar has no dots');
	door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const row = await vi.waitFor(
		() => {
			const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
				words(one).startsWith('Open in Theater')
			);
			flushSync();
			if (!found)
				throw new Error(
					'no Open in Theater row behind the door: ' +
						[...document.querySelectorAll('[role="menuitem"]')].map(words).join(' / ')
				);
			return found;
		},
		{ timeout: 5000 }
	);
	row.click();
	flushSync();
}

vi.setConfig({ testTimeout: 30_000 });

describe('Open in Theater', () => {
	it('hands the picked Loops on the Loops wall, two of one video as two', async () => {
		await grid({ source: LOOP_SOURCE });
		pick(2);
		expect(host.querySelectorAll('.picked').length).toBeGreaterThan(0);
		const bar = document.querySelector('.bar');
		expect(bar && words(bar)).toContain('2 Loops selected');
		expect(bar?.querySelector('[aria-label="More for 2 Loops"]')).not.toBeNull();

		await pressOpenInTheater();

		expect(hand).toHaveBeenCalledTimes(1);
		expect(hand).toHaveBeenCalledWith(handedLoops(['m0', 'm1']));
		expect(navigation.goto).toHaveBeenCalledWith('/theater');
		// The bar leaves on a transition, so it is the tiles that say the pick was let go.
		expect(host.querySelectorAll('.picked'), 'the selection was not let go').toHaveLength(0);
	});

	it('hands files on a wall of files, as before', async () => {
		await grid();
		pick(2);

		await pressOpenInTheater();

		expect(hand).toHaveBeenCalledWith(handedFiles(['a0', 'a1']));
	});
});
