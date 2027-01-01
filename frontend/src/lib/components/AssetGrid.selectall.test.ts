import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { LOOP_SOURCE, MOST_SELECTED } from '$lib/grid/grid.svelte';

const LIBRARY = 1200;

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

function pickOne(): string[] {
	const drawn = tiles();
	expect(drawn.length, 'the wall drew no tiles at all').toBeGreaterThan(0);
	drawn[0].dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true })
	);
	flushSync();
	return drawn.map((tile) => tile.getAttribute('data-tile') ?? '');
}

function barButton(words: string): HTMLButtonElement {
	const found = [...host.querySelectorAll('.bar button')].find((one) =>
		(one.textContent ?? '')
			.replace(/[\uE000-\uF8FF]/g, '')
			.trim()
			.startsWith(words)
	);
	if (!(found instanceof HTMLButtonElement)) {
		throw new Error(`no bar button saying ${words}, the bar says ${barWords()}`);
	}
	return found;
}

function barWords(): string {
	return (host.querySelector('.bar')?.textContent ?? '(no bar)')
		.replace(/[\uE000-\uF8FF]/g, '')
		.trim();
}

async function favorite(): Promise<void> {
	barButton('Add to').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const heart = await vi.waitFor(
		() => {
			const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
				(one) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim() === 'Favorites'
			);
			if (!found) throw new Error('no Favorites row in Add to');
			return found;
		},
		{ timeout: 5000 }
	);
	heart.click();
	flushSync();
}

async function pickTheWholeQuery(counted = 'files'): Promise<void> {
	barButton('Select').click();
	await vi.waitFor(() => {
		flushSync();
		if (!barWords().includes(`${MOST_SELECTED.toLocaleString()} ${counted} selected`)) {
			throw new Error(`still reading: the bar says ${barWords()}`);
		}
	});
}

vi.setConfig({ testTimeout: 30_000 });

describe('picking the whole question and then acting on it', () => {
	it('sends every id the pick was made of, not the page that is loaded', async () => {
		await grid();
		const onPage = pickOne();
		expect(barWords()).toContain('1 file selected');
		expect(barButton('Select').textContent).toContain(MOST_SELECTED.toLocaleString());

		await pickTheWholeQuery();

		await favorite();
		await vi.waitFor(() => {
			flushSync();
			if (asked.favorited.flat().length < MOST_SELECTED) throw new Error('not all sent yet');
		});

		const sent = asked.favorited.flat();
		expect(sent).toHaveLength(MOST_SELECTED);
		expect(sent[0]).toBe('a0');
		expect(sent[MOST_SELECTED - 1]).toBe(`a${MOST_SELECTED - 1}`);
		expect(onPage.length).toBeLessThan(MOST_SELECTED);
	});

	it('splits the write at the server cap rather than sending one enormous request', async () => {
		await grid();
		pickOne();
		await pickTheWholeQuery();

		await favorite();
		await vi.waitFor(() => {
			flushSync();
			if (asked.favorited.flat().length < MOST_SELECTED) throw new Error('not all sent yet');
		});

		expect(asked.favorited.length).toBeGreaterThan(1);
		for (const chunk of asked.favorited) expect(chunk.length).toBeLessThanOrEqual(500);
	});

	it('names the FILE on a wall of moments, for the rows the page never held', async () => {
		await grid({ source: LOOP_SOURCE });
		pickOne();
		await pickTheWholeQuery('Loops');

		await favorite();
		await vi.waitFor(() => {
			flushSync();
			if (asked.favorited.flat().length < MOST_SELECTED) throw new Error('not all sent yet');
		});

		const sent = asked.favorited.flat();
		expect(sent[0]).toBe('a0');
		expect(sent[MOST_SELECTED - 1]).toBe(`a${MOST_SELECTED - 1}`);
		expect(sent.some((id) => id.startsWith('m'))).toBe(false);
	});

	it('a pick made on the wall still sends only what was picked', async () => {
		await grid();
		pickOne();

		await favorite();
		await settle();

		expect(asked.favorited.flat()).toEqual(['a0']);
	});
});
