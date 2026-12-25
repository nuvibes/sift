/*
 * A wall of files as somebody uses it: pressing a tile opens its file among its neighbours, the
 * pager's first and last, a hidden file's mark, and what the wall says when the server stops early,
 * cannot read a filter or fails.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';

const server = vi.hoisted(() => ({
	ids: [] as string[],
	extra: {} as Record<string, unknown>,
	hidden: new Set<string>(),
	fail: false
}));
const opened = vi.hoisted(() => [] as unknown[][]);

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets') {
				if (server.fail) throw new Error('The library could not be read.');
				const query = options?.query ?? {};
				let offset = Number(query.offset ?? 0);
				if ('from' in query) offset = Math.max(0, server.ids.indexOf(String(query.from)));
				if ('after' in query) offset = server.ids.indexOf(String(query.after)) + 1;
				const limit = Number(query.limit ?? 24);
				const items = server.ids.slice(offset, offset + limit).map((id) => ({
					id,
					media_type: 'video',
					duration_ms: 4000,
					width: 16,
					height: 9,
					thumb: true,
					favorite: false,
					rating: 0,
					concealed: false,
					shared: false,
					hidden: server.hidden.has(id),
					original_filename: `${id}.mp4`
				}));
				return {
					items,
					total: server.ids.length,
					limit,
					offset,
					complete: true,
					...server.extra
				};
			}
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			return {};
		}),
		post: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	}
}));
vi.mock('$lib/player/asset-view', async (importActual) => ({
	...(await importActual<typeof import('$lib/player/asset-view')>()),
	openAsset: (...args: unknown[]) => void opened.push(args)
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { state: {}, url: new URL('http://localhost/browse') }
}));

class FakeObserver {
	observe() {}
	unobserve() {}
	disconnect() {}
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.stubGlobal('IntersectionObserver', FakeObserver);
	Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
		configurable: true,
		get: () => 1200
	});
	Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
		configurable: true,
		get: () => 900
	});
	server.ids = Array.from({ length: 300 }, (_unused, index) => `a${index}`);
	server.extra = {};
	server.hidden = new Set();
	server.fail = false;
	opened.length = 0;
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
});

vi.setConfig({ testTimeout: 30_000 });

async function settle() {
	for (let round = 0; round < 6; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

async function wall() {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here' }
	});
	await settle();
	await settle();
}

const tiles = () =>
	[...host.querySelectorAll('[data-tile-id]')].map((one) => one.getAttribute('data-tile-id'));

async function press(label: string) {
	const button = host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
	expect(button, `no ${label} button`).not.toBeNull();
	button?.click();
	await settle();
	await settle();
}

describe('pressing a tile', () => {
	it('opens its file over the wall, with the files on screen as its neighbours', async () => {
		await wall();

		host.querySelector<HTMLElement>('[data-tile-id="a2"] .tile')?.click();
		flushSync();

		expect(opened).toHaveLength(1);
		const [file, among] = opened[0] as [string, { id: string }[]];
		expect(file).toBe('a2');
		// Every row loaded, which is more than the rows drawn on screen, in wall order.
		expect(among.map((one) => one.id).slice(0, tiles().length)).toEqual(tiles());
	});

	it('opens nothing for a press that begins a pick', async () => {
		await wall();
		const tile = host.querySelector<HTMLElement>('[data-tile-id="a2"] .tile')!;

		tile.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		tile.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, button: 0 }));
		tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
		flushSync();

		expect(opened).toEqual([]);
	});
});

describe('the pager', () => {
	it('goes to the last page and back to the first', async () => {
		await wall();
		expect(tiles()[0]).toBe('a0');

		await press('Go to the last page');
		// The page that ends at the library's end; only the rows on screen are drawn.
		expect(Number(tiles()[0]?.slice(1))).toBeGreaterThan(200);
		expect(tiles()).not.toContain('a0');

		await press('Go to the first page');
		expect(tiles()[0]).toBe('a0');
	});
});

describe('a hidden file', () => {
	it("opens the sheet that says who may see it from its mark, by the file's name", async () => {
		server.hidden = new Set(['a1']);
		await wall();
		const mark = host.querySelector<HTMLButtonElement>(
			'[data-tile-id="a1"] button[aria-label$=". Open hidden"]'
		);
		expect(mark, 'no hidden mark on the hidden file').not.toBeNull();

		mark?.click();
		await settle();

		const sheet = document.querySelector('[role="dialog"], [role="alertdialog"]');
		expect(sheet?.textContent).toContain('a1.mp4');
	});
});

describe('what the wall says', () => {
	it('says Sift stopped looking when the server did not fill the page', async () => {
		server.extra = { complete: false };
		await wall();

		expect(host.querySelector('.stopped')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'Sift only checks the 500 files closest to your search. To find other files, search for something else or remove a filter.'
		);
	});

	it('names each filter that could not be read, and why', async () => {
		server.extra = { problems: [{ field: 'tags', value: 'nowhere', reason: 'no such tag' }] };
		await wall();

		expect(host.textContent).toContain("tags:nowhere couldn't be read");
		expect(host.textContent).toContain('no such tag');
	});

	it("says the server's reason when the files cannot be read", async () => {
		server.fail = true;
		await wall();

		expect(host.querySelector('.note')?.textContent).toBe('The library could not be read.');
	});
});
