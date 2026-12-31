/* A Collection's Files tab is the wall every wall of files is: what somebody is doing on it holds
 * its tiles still, a pick can reach past the page, and a drop anywhere on it adds the files. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { ASSIGN_TYPE } from '$lib/components/common/drag-assign.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import { gridSort } from '$lib/grid/sort-state.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

const server = vi.hoisted(() => ({
	files: [] as string[],
	pinned: new Set<string>(),
	reads: [] as Record<string, unknown>[],
	wrote: [] as [string, Record<string, unknown>][],
	rowFails: false
}));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const get = async (path: string, options?: { query?: Record<string, unknown> }) => {
		if (path === '/collections/c1/items') {
			const query = options?.query ?? {};
			server.reads.push(query);
			const offset = Number(query.offset ?? 0);
			const limit = Number(query.limit ?? 50);
			// What a pick leaves, so its number is told from the whole's.
			const all = query.people ? server.files.slice(0, 7) : server.files;
			const kept = [
				...all.filter((id) => server.pinned.has(id)),
				...all.filter((id) => !server.pinned.has(id))
			];
			return {
				items: kept.slice(offset, offset + limit).map((id) => ({
					id,
					media_type: 'image',
					width: 1920,
					height: 1080,
					thumb: true,
					art: null,
					original_filename: `${id}.jpg`,
					pinned: server.pinned.has(id),
					favorite: false,
					rating: null,
					concealed: false
				})),
				total: kept.length,
				limit,
				offset,
				complete: true
			};
		}
		if (path === '/collections/c1') {
			if (server.rowFails) throw new Error('no answer');
			const item_count = server.files.length;
			return { id: 'c1', name: 'Long reel', item_count, cover_asset_id: 'a1' };
		}
		if (path === '/collections/c1/tags') return [];
		return { items: [], total: 0 };
	};
	const write = async (path: string, options?: { body?: Record<string, unknown> }) => {
		const body = options?.body ?? {};
		server.wrote.push([path, body]);
		const ids = (body.asset_ids ?? []) as string[];
		if (body.action === 'remove') server.files = server.files.filter((id) => !ids.includes(id));
		if (body.action === 'add') server.files = [...ids, ...server.files];
		const pin = /^\/assets\/(\w+)\/pin$/.exec(path);
		if (pin) server.pinned.add(pin[1]);
		if (path === '/assets/pin') for (const id of ids) server.pinned.add(id);
		return { changed: ids.length || 1, skipped: 0, id: 'c1', name: 'Long reel', pinned: true };
	};
	return { ...real, api: { get, post: write, put: write, del: write } };
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/collections/c1') }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		params: { id: 'c1' },
		get url() {
			return at.url;
		}
	}
}));

const Page = (await import('./+page.svelte')).default;

let host: HTMLElement;
let drawn: ReturnType<typeof mount>;

beforeEach(() => {
	gridSort.set('newest');
	session.viewer = { role: 'admin' } as Viewer;
	[server.reads, server.wrote, server.rowFails] = [[], [], false];
	server.files = Array.from({ length: 250 }, (_, index) => `a${index}`);
	server.pinned = new Set();
	at.url = new URL('http://localhost/collections/c1');
	for (const [name, value] of [
		['clientWidth', 1200],
		['clientHeight', 900]
	] as const)
		Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get: () => value });
});

afterEach(() => {
	unmount(drawn);
	document.body.innerHTML = '';
	session.viewer = undefined;
	toasts.clear();
	for (const name of ['clientWidth', 'clientHeight'])
		delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
});

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
	}
	flushSync();
}

async function open(search = '') {
	at.url = new URL(`http://localhost/collections/c1${search}`);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	await settle();
}

const tile = (id: string) => host.querySelector<HTMLElement>(`[data-tile-id="${id}"]`);
const first = () => host.querySelector('[data-tile-id]')?.getAttribute('data-tile-id');
const pointer = (type: string, on: EventTarget) =>
	on.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, buttons: 1 }));

async function pick(...ids: string[]) {
	for (const id of ids)
		tile(id)!
			.querySelector('.tile-frame')!
			.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
	await settle();
}

/** The rows of the menu a right-click on this tile opens. */
async function menuOf(id: string): Promise<HTMLElement[]> {
	tile(id)!
		.querySelector('[data-context-menu-trigger]')!
		.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: 10, clientY: 10 }));
	return vi.waitFor(() => {
		const rows = [...document.querySelectorAll<HTMLElement>('.ui-menu [role^="menuitem"]')];
		expect(rows.length).toBeGreaterThan(2);
		return rows;
	});
}

async function press(from: Iterable<HTMLElement>, words: string) {
	const found = [...from].find((one) => one.textContent?.trim().endsWith(words));
	expect(found, [...from].map((one) => one.textContent).join('|')).toBeDefined();
	found!.click();
	await settle();
}

const buttons = () => document.querySelectorAll<HTMLElement>('button');
const barCount = () => host.querySelector('.bar .count')?.textContent ?? '';

async function removeWhatIsPicked(on: string) {
	await press(await menuOf(on), 'Remove from this Collection');
	const yes = await vi.waitFor(() => {
		const button = document.querySelector<HTMLButtonElement>('button.confirm');
		expect(button).not.toBeNull();
		return button!;
	});
	yes.click();
	await settle();
}

function drop(type: string, ids = ['new1']) {
	const event = new Event(type, { bubbles: true, cancelable: true });
	const carried = JSON.stringify({ kind: 'asset', ids });
	Object.defineProperty(event, 'dataTransfer', {
		value: {
			types: [ASSIGN_TYPE],
			getData: (kind: string) => (kind === ASSIGN_TYPE ? carried : '')
		}
	});
	host.querySelector('[aria-label="Collection contents"] .frame-body')!.dispatchEvent(event);
	flushSync();
	return event;
}

const tabNumber = () =>
	[...host.querySelectorAll('a')]
		.find((one) => one.textContent?.trim().startsWith('Files'))
		?.textContent?.replace(/\D/g, '');

describe('files added while somebody is doing something on the wall', () => {
	const under: [string, () => unknown, () => unknown][] = [
		['a press', () => pointer('pointerdown', tile('a1')!), () => pointer('pointerup', window)],
		[
			'a menu',
			() => menuOf('a1'),
			() =>
				document.dispatchEvent(
					new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
				)
		]
	];

	it.each(under)('wait during %s, and come in by themselves after', async (_what, begin, end) => {
		await open();
		await begin();
		await settle();
		server.files = ['new1', ...server.files];
		libraryChanges.changed();
		await settle();
		expect(tile('new1'), 'a tile was put in under it').toBeNull();
		end();
		await settle();
		await settle();
		expect(tile('new1'), 'what waited never came in').not.toBeNull();
	});
});

describe('a drop anywhere on the tab', () => {
	it('is offered while it is over the page, adds the files, and draws them', async () => {
		await open();
		const zone = host.querySelector('[aria-label="Collection contents"]')!;
		drop('dragenter');
		expect(zone.classList.contains('dropping')).toBe(true);
		expect(drop('drop').defaultPrevented).toBe(true);
		await settle();
		expect(zone.classList.contains('dropping')).toBe(false);
		expect(server.wrote).toContainEqual([
			'/collections/c1/items',
			{ asset_ids: ['new1'], action: 'add' }
		]);
		expect(tile('new1')).not.toBeNull();
		expect(host.textContent).toContain('251 files');
	});

	it('is not taken from a guest', async () => {
		session.viewer = { role: 'guest' } as Viewer;
		await open();
		drop('dragenter');
		expect(host.querySelector('.dropping')).toBeNull();
		expect(drop('drop').defaultPrevented).toBe(false);
		expect(server.wrote).toEqual([]);
	});
});

describe('picked files', () => {
	it('are let go by Escape, and come back by Ctrl+Z', async () => {
		await open();
		await pick('a1', 'a2');
		expect(barCount()).toContain('2');
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		await settle();
		expect(host.querySelectorAll('.picked')).toHaveLength(0);
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', ctrlKey: true, bubbles: true }));
		await settle();
		expect(barCount()).toContain('2');
	});

	it('leave the Collection together, and the bar goes with them', async () => {
		await open();
		await pick('a1', 'a2');
		await removeWhatIsPicked('a2');
		expect(server.files).toHaveLength(248);
		expect([tile('a1'), tile('a2')]).toEqual([null, null]);
		expect(host.querySelectorAll('.picked')).toHaveLength(0);
		expect(host.textContent).toContain('248 files');
	});

	it('can be every file in it, past the page, and nothing stays picked once they are out', async () => {
		await open();
		await pick('a1');
		await press(buttons(), 'Select all 250');
		expect(barCount()).toContain('250');
		await removeWhatIsPicked('a1');
		expect(server.files).toEqual([]);
		expect(barCount()).not.toContain('250');
		expect(host.textContent).toContain('This Collection is empty');
	});
});

describe('the cover', () => {
	it('dims the row on the file that is the cover, and says why', async () => {
		await open();
		const row = (await menuOf('a1')).find((one) => one.textContent?.includes('This is the cover'));
		expect(row?.textContent).toContain('This file is already the cover');
		expect(row?.getAttribute('aria-disabled')).toBe('true');
	});

	it('is one file however many are picked, and is never set to what it is', async () => {
		await open();
		await pick('a1', 'a2');
		const covers = () => server.wrote.filter(([path]) => path.endsWith('/cover'));
		await press(await menuOf('a1'), 'Choose as the cover');
		expect(covers()).toEqual([]);
		expect(toasts.items.map((one) => one.message)).toEqual(['This file is already the cover']);
		await press(await menuOf('a2'), 'Choose as the cover');
		expect(covers()).toMatchObject([['/collections/c1/cover', { asset_id: 'a2' }]]);
	});
});

it('puts a pinned file first once it is pinned', async () => {
	await open();
	expect(first()).toBe('a0');
	await press(await menuOf('a5'), 'Pin');
	await settle();
	expect(first()).toBe('a5');
});

describe("the Files tab's number", () => {
	it('stands on every other tab, without the files being read there', async () => {
		await open('?show=people');
		expect(tabNumber()).toBe('250');
		expect(server.reads).toEqual([]);
	});

	it('is what the picks left, on another tab too', async () => {
		await open('?show=tags&people=Ada');
		expect(tabNumber()).toBe('7');
	});
});

it('says its row could not be read in place of the files, with who the page is about over it', async () => {
	server.rowFails = true;
	await open();
	expect(host.querySelectorAll('p.problem')).toHaveLength(1);
	expect(host.textContent).toContain("Sift couldn't load this Collection.");
	expect(host.querySelector('[data-tile-id]')).toBeNull();
	server.rowFails = false;
	libraryChanges.changed();
	await settle();
	expect(host.querySelector('p.problem')).toBeNull();
	expect(tile('a0')).not.toBeNull();
});
