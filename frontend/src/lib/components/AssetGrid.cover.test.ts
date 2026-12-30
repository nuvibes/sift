/*
 * What a wall of files does past being looked at: the menu and the bar over what is picked, a drag
 * out of it, files leaving or changing elsewhere, and the lines it says about itself.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type ComponentProps } from 'svelte';

const server = vi.hoisted(() => ({
	total: 60,
	/** Rows by id, over what every row carries. */
	rows: {} as Record<string, Record<string, unknown>>,
	/** Whether a read as large as a whole-query pick makes is refused. */
	refusesTheWhole: false,
	/** Whether a read is left waiting, so what moves meanwhile moved without it. */
	holdsReads: false,
	reads: [] as Record<string, unknown>[],
	posts: [] as { path: string; body: unknown }[],
	answers: {} as Record<string, unknown>
}));

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets') {
				const query = options?.query ?? {};
				server.reads.push(query);
				if (server.holdsReads) await new Promise(() => {});
				const limit = Number(query.limit ?? 24);
				if (server.refusesTheWhole && limit > 100) throw new Error('down');
				const offset = Number(query.offset ?? 0);
				const count = Math.max(0, Math.min(limit, server.total - offset));
				return {
					items: Array.from({ length: count }, (_unused, index) => {
						const id = `a${offset + index}`;
						return {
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
							original_filename: `${id}.mp4`,
							...server.rows[id]
						};
					}),
					total: server.total,
					limit,
					offset,
					complete: true
				};
			}
			if (path in server.answers) return server.answers[path];
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			if (path.startsWith('/sharing')) return path.endsWith('/on') ? { groups: [] } : [];
			return {};
		}),
		post: vi.fn(async (path: string, options?: { body?: unknown }) => {
			server.posts.push({ path, body: options?.body });
			return { changed: 1, skipped: 0, reason: null };
		}),
		put: vi.fn(async (path: string, options?: { body?: object }) => ({
			asset_id: path.split('/')[2],
			favorite: false,
			rating: null,
			...options?.body
		})),
		del: vi.fn(async () => undefined)
	}
}));

const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse') }));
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

const dragOut = vi.hoisted(() => vi.fn<(event: DragEvent, asset: object) => boolean>());
vi.mock('$lib/capture/copy-out', async (importActual) => ({
	...(await importActual<typeof import('$lib/capture/copy-out')>()),
	dragOut
}));

import AssetGrid from './AssetGrid.svelte';
import { capture } from '$lib/capture/capture.svelte';
import { ASSIGN_TYPE } from '$lib/components/common/drag-assign.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { coverage } from '$lib/jobs/semantic-runs.svelte';
import { assetState, filesGone } from '$lib/library/changes.svelte';
import { live } from '$lib/shell/live.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { swapMode } from '$lib/swap/mode.svelte';
import { appearance } from '$lib/theme/appearance.svelte';

vi.setConfig({ testTimeout: 30_000 });

const BOX = { clientWidth: 1200, clientHeight: 900 };
const was = Object.fromEntries(
	Object.keys(BOX).map((name) => [
		name,
		Object.getOwnPropertyDescriptor(HTMLElement.prototype, name)
	])
);
let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	Object.assign(server, {
		total: 60,
		rows: {},
		refusesTheWhole: false,
		holdsReads: false,
		reads: [],
		posts: [],
		answers: {}
	});
	at.url = new URL('http://localhost/browse');
	dragOut.mockReset().mockReturnValue(false);
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
	vi.spyOn(toasts, 'show').mockReturnValue(0);
	for (const [name, value] of Object.entries(BOX))
		Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get: () => value });
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	for (const [name, before] of Object.entries(was)) {
		if (before) Object.defineProperty(HTMLElement.prototype, name, before);
		else Reflect.deleteProperty(HTMLElement.prototype, name);
	}
	session.viewer = undefined;
	swapMode.leave();
	capture.imports = [];
	appearance.importingTiles = false;
	live.standing = 'opening';
	coverage.described = 0;
	coverage.library = 0;
	vi.restoreAllMocks();
});

async function eventually(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

async function wall(props: Partial<ComponentProps<typeof AssetGrid>> = {}) {
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here', ...props }
	});
	if (server.total > 0) await eventually(() => expect(tile('a0')).not.toBeNull());
}

const words = (node: Element | null | undefined) =>
	(node?.textContent ?? '')
		.replace(/[\uE000-\uF8FF]/g, '')
		.replace(/\s+/g, ' ')
		.trim();
const said = () => vi.mocked(toasts.show).mock.calls.map(([one]) => wordsOf(one));
const tile = (id: string) => host.querySelector<HTMLElement>(`[data-tile-id="${id}"]`)!;
const drawn = () =>
	[...host.querySelectorAll('[data-tile-id]')].map((one) => one.getAttribute('data-tile-id'));
const picked = () => host.querySelectorAll('.tile.picked').length;
const heart = (id: string) => tile(id).querySelector('[aria-label="Remove from favorites"]');
const row = (label: string) =>
	[
		...([...document.querySelectorAll('[role="menu"]')]
			.at(-1)
			?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])
	].find((one) => words(one) === label);

function pick(...ids: string[]) {
	for (const id of ids) {
		tile(id).dispatchEvent(
			new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
		);
		flushSync();
	}
}

async function menuOn(element: Element, holding: string) {
	element.dispatchEvent(
		new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 40, clientY: 40 })
	);
	await eventually(() => expect(row(holding), `no row reading ${holding}`).toBeDefined());
}

/** Right-click a tile and choose a row. */
async function choose(id: string, label: string) {
	await menuOn(tile(id).querySelector('.tile')!, label);
	row(label)!.click();
	flushSync();
}

const markup = (html: string) => createRawSnippet(() => ({ render: () => html }));

const picks = () =>
	[...host.querySelectorAll('[data-tile-id]')]
		.filter((one) => one.querySelector('[data-picked], .picked, [aria-pressed="true"]'))
		.map((one) => one.getAttribute('data-tile-id'));
const headed = () => words(document.querySelector('[role="menu"] .menu-heading'));

describe("a tile's menu", () => {
	it('acts on the file it opens on without selecting it', async () => {
		await wall();
		await menuOn(tile('a1').querySelector('.tile')!, 'Hide');
		expect(picks()).toEqual([]);
		expect(headed()).toBe('1 file');
	});

	it('acts on the selection when the file is part of one', async () => {
		await wall();
		pick('a0', 'a2');
		await menuOn(tile('a2').querySelector('.tile')!, 'Hide');
		expect(picks()).toEqual(['a0', 'a2']);
		expect(headed()).toBe('2 files');
	});

	it('acts on a file outside the selection alone, and keeps the selection', async () => {
		await wall();
		pick('a0', 'a2');
		await menuOn(tile('a1').querySelector('.tile')!, 'Hide');
		expect(picks()).toEqual(['a0', 'a2']);
		expect(headed()).toBe('1 file');
	});

	it('takes the file off the wall when it is hidden, leaving the rest', async () => {
		await wall();
		await choose('a1', 'Hide');

		await eventually(() => expect(drawn().slice(0, 2)).toEqual(['a0', 'a2']));
		expect(server.posts).toContainEqual({
			path: '/assets/vault',
			body: { asset_ids: ['a1'], vault: true }
		});
	});

	it('takes a file off the wall of hidden files once it is not hidden', async () => {
		server.rows = { a1: { hidden: true } };
		await wall({ query: { hidden: 'true' } });
		server.holdsReads = true;
		await choose('a1', 'Unhide');

		await eventually(() => expect(drawn().slice(0, 2)).toEqual(['a0', 'a2']));
		expect(server.posts).toContainEqual({
			path: '/assets/vault',
			body: { asset_ids: ['a1'], vault: false }
		});
	});

	it('acts on everything picked, in the order on the wall, when its tile is one of them', async () => {
		await wall();
		pick('a3', 'a1');
		await choose('a3', 'Hide');

		await eventually(() =>
			expect(server.posts).toContainEqual({
				path: '/assets/vault',
				body: { asset_ids: ['a1', 'a3'], vault: true }
			})
		);
	});

	it('acts on its own tile alone when other files are picked', async () => {
		await wall();
		pick('a1', 'a3');
		await choose('a2', 'Hide');

		await eventually(() =>
			expect(server.posts).toContainEqual({
				path: '/assets/vault',
				body: { asset_ids: ['a2'], vault: true }
			})
		);
	});

	it('takes every file picked off together when they are removed', async () => {
		await wall();
		pick('a0', 'a2');
		await choose('a0', 'Remove');
		await eventually(() => expect(document.querySelector('[role="alertdialog"]')).not.toBeNull());
		[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
			.find((one) => words(one) === 'Remove from Sift' && !one.closest('.tiers'))!
			.click();

		await eventually(() => expect(drawn().slice(0, 2)).toEqual(['a1', 'a3']));
		expect(server.posts).toContainEqual({
			path: '/assets/delete',
			body: { asset_ids: ['a0', 'a2'], mode: 'sift' }
		});
	});

	it('pins a file on a wall somebody arranges, and reads its new place', async () => {
		await wall({ pinnable: true });
		const reads = server.reads.length;
		await choose('a4', 'Pin');

		await eventually(() => expect(server.reads.length).toBeGreaterThan(reads));
		expect(server.posts.some((one) => JSON.stringify(one.body).includes('a4'))).toBe(true);
	});

	it("draws the screen's own rows, handed a way to take the tile off", async () => {
		let forget: (id: string) => void = () => {};
		await wall({
			menuExtra: createRawSnippet<[{ id: string }, { forget: (id: string) => void }]>(
				(item, hands) => {
					forget = hands().forget;
					return { render: () => `<p class="own">About ${item().id}</p>` };
				}
			) as ComponentProps<typeof AssetGrid>['menuExtra']
		});
		await menuOn(tile('a1').querySelector('.tile')!, 'Hide');
		expect(words(document.querySelector('[role="menu"] .own'))).toBe('About a1');

		forget('a1');
		flushSync();

		expect(drawn().slice(0, 2)).toEqual(['a0', 'a2']);
	});

	it("adds the wall's own verbs, handed the rows picked", async () => {
		const forgotten = vi.fn();
		await wall({
			extraVerbs: (rows, grid) => [
				{
					id: 'forget',
					label: 'Forget these',
					icon: 'close',
					group: 'change',
					run: () => {
						forgotten(rows);
						for (const id of rows) grid.forget(id);
					}
				}
			]
		});
		pick('a0', 'a1');
		await choose('a1', 'Forget these');

		expect(forgotten).toHaveBeenCalledWith(['a0', 'a1']);
		expect(drawn()[0]).toBe('a2');
	});
});

describe('dragging a tile', () => {
	function drag(id: string) {
		const carried: Record<string, string> = {};
		const event = new Event('dragstart', { bubbles: true, cancelable: true });
		Object.defineProperty(event, 'dataTransfer', {
			value: { setData: (type: string, value: string) => (carried[type] = value) }
		});
		tile(id).dispatchEvent(event);
		return carried[ASSIGN_TYPE] ? JSON.parse(carried[ASSIGN_TYPE]) : null;
	}

	it('carries its file, or every file picked with it, to be dropped on a card', async () => {
		await wall();
		expect(drag('a2')).toEqual({ kind: 'asset', ids: ['a2'] });

		pick('a3', 'a1');
		expect(drag('a1')).toEqual({ kind: 'asset', ids: ['a1', 'a3'] });
	});

	it('takes the file itself out where the app can, and carries nothing else', async () => {
		dragOut.mockReturnValue(true);
		await wall();

		expect(drag('a2')).toBeNull();
		expect(dragOut).toHaveBeenCalledWith(expect.anything(), { id: 'a2', filename: 'a2.mp4' });
	});
});

describe('the bar over a pick', () => {
	it('lets go of everything picked', async () => {
		await wall();
		pick('a0', 'a1');
		expect(picked()).toBe(2);

		host.querySelector<HTMLButtonElement>('[aria-label="Clear selection"]')!.click();
		flushSync();

		expect(picked()).toBe(0);
	});

	it('picks nothing more and says so when the whole question cannot be read', async () => {
		server.total = 400;
		await wall();
		pick('a0');
		server.refusesTheWhole = true;
		[...host.querySelectorAll<HTMLButtonElement>('.bar button')]
			.find((one) => words(one) === 'Select all 400')!
			.click();

		await eventually(() =>
			expect(said()).toEqual([
				"Sift couldn't read every file that matches, so no files were selected"
			])
		);
		expect(picked()).toBe(1);
	});
});

describe('a file changed somewhere else', () => {
	it('leaves the wall when it is gone', async () => {
		await wall();
		filesGone.left(['a0', 'a1', 'elsewhere']);

		await eventually(() => expect(drawn()[0]).toBe('a2'));
	});

	it('wears the heart it was given', async () => {
		await wall();
		expect(heart('a1')).toBeNull();
		assetState.changed({
			asset_id: 'a1',
			favorite: true,
			rating: 8,
			views: 2
		} as Parameters<typeof assetState.changed>[0]);

		await eventually(() => expect(heart('a1')).not.toBeNull());
		expect(heart('a2')).toBeNull();
	});

	it('leaves a wall of favorites with its heart, taken off on the tile itself', async () => {
		server.rows = { a0: { favorite: true }, a1: { favorite: true } };
		await wall({ query: { fav: 'yes' } });

		server.holdsReads = true;
		heart('a0')!.closest('button')!.click();

		await eventually(() => expect(drawn()[0]).toBe('a1'));
	});
});

describe('the marks on a tile', () => {
	it('open sharing on that file', async () => {
		server.rows = { a1: { shared: true, shared_here: true } };
		await wall();
		const mark = tile('a1').querySelector<HTMLButtonElement>('button[aria-label$="Open sharing"]');
		expect(mark, 'no sharing mark').not.toBeNull();
		mark!.click();

		await eventually(() =>
			expect(words(document.querySelector('[role="dialog"]'))).toContain('a1.mp4')
		);
	});
});

describe('pointing at a tile', () => {
	it('asks for its clip only when one was built', async () => {
		server.rows = { a1: { preview: true, art: 'token-1' } };
		const fetched = vi
			.spyOn(globalThis, 'fetch')
			.mockImplementation(async () => new Response(new Blob(['clip'])));
		await wall();
		const point = (id: string) =>
			tile(id).querySelector('.tile')!.dispatchEvent(new PointerEvent('pointerenter'));

		point('a2');
		point('a1');

		await eventually(() => expect(fetched).toHaveBeenCalled());
		expect(fetched.mock.calls.map(([url]) => String(url))).toEqual([
			expect.stringContaining('/a1/')
		]);
	});
});

describe('a file no swap will send', () => {
	it('is not picked for the swap, and the press says why', async () => {
		server.rows = { a1: { swap_refused: true } };
		server.answers['/swap/keep-out/asset/a1'] = {
			kept_local_here: false,
			kept_out_here: true,
			by: []
		};
		await wall();
		swapMode.enter();
		flushSync();

		tile('a1').querySelector<HTMLElement>('.tile')!.click();
		await eventually(() => expect(said()).toHaveLength(1));

		expect(said()[0]).toContain("a1.mp4 isn't offered");
		expect(swapMode.picks).toEqual([]);
	});
});

describe('the position in the pager', () => {
	it('goes to the page that starts at the file typed', async () => {
		server.total = 300;
		await wall();
		host.querySelector<HTMLButtonElement>('[aria-label="Go to a position"]')!.click();
		flushSync();
		const box = host.querySelector<HTMLInputElement>('.jump input')!;
		box.value = '101';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));

		await eventually(() => expect(drawn()[0]).toBe('a100'));
	});
});

describe('what the wall says about itself', () => {
	it('names a file being taken in, in place of the empty sentence', async () => {
		server.total = 0;
		await wall();
		await eventually(() => expect(words(host)).toContain('Nothing here'));

		appearance.importingTiles = true;
		capture.imports = [{ id: 'job-1', name: 'beach.mp4' }];
		flushSync();

		expect(host.querySelector('[aria-label="Importing beach.mp4"]')).not.toBeNull();
		expect(words(host)).not.toContain('Nothing here');
	});

	it('says how much of the library a search by meaning reaches, until it is all of it', async () => {
		server.answers['/semantic/coverage'] = { described: 1200, library: 5000 };
		at.url = new URL('http://localhost/browse?q=beach&meaning=1');
		await wall();
		await eventually(() =>
			expect(words(host.querySelector('.described'))).toBe(
				`Smart Search can find ${(1200).toLocaleString()} of the ${(5000).toLocaleString()} files Sift has read so far.`
			)
		);

		coverage.described = 5000;
		flushSync();
		expect(host.querySelector('.described')).toBeNull();
	});

	it('says when it has stopped following the library', async () => {
		await wall();
		expect(host.querySelector('.paused')).toBeNull();

		live.standing = 'reconnecting';
		flushSync();
		expect(words(host.querySelector('.paused'))).toBe('Reconnecting\u2026');
	});
});

describe('what a screen puts around the wall', () => {
	it("draws the wall's own band under the title and above the files", async () => {
		await wall({ beneath: markup('<p class="band">Folders</p>') });
		const band = host.querySelector('.band')!;

		expect(words(band)).toBe('Folders');
		expect(
			band.compareDocumentPosition(tile('a0')) & Node.DOCUMENT_POSITION_FOLLOWING
		).toBeTruthy();
	});

	it("opens the screen's menu on the ground, and the file's on a tile", async () => {
		await wall({ background: markup('<p class="ground">Create folder</p>') });
		const wallBox = host.querySelector('.wall')!;
		wallBox.dispatchEvent(
			new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 4, clientY: 4 })
		);

		await eventually(() =>
			expect(words(document.querySelector('[role="menu"] .ground'))).toBe('Create folder')
		);
		expect(tile('a0'), 'the files went with the ground').not.toBeNull();
	});
});
