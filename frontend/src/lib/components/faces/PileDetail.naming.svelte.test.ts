// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Naming the faces of one group from the bar's picker, as somebody here or somebody new, and
 * finding the faces to name: picking by a long press, turning the pages and the page's own menu.
 * The server's answers are faked.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const at = vi.hoisted(() => ({
	url: new URL('http://localhost/organize/faces-to-name/pile-1')
}));
const said = vi.hoisted(() => [] as string[]);
const server = vi.hoisted(() => ({
	posted: [] as { path: string; body: unknown }[],
	offsets: [] as number[],
	total: 3,
	status: 'open',
	refuses: false,
	/** Held answers of the group's pages, by the offset asked for. */
	held: new Map<number, Promise<void>>(),
	tracks: null as null | (() => unknown)
}));

vi.mock('$app/state', () => ({
	page: {
		get url() {
			return at.url;
		},
		params: { id: 'pile-1' },
		state: {}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: () => {}, pushState: () => {} }));
vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	reloadOnLibraryChange: () => {}
}));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: (words: ToastWords) => said.push(wordsOf(words)) }
}));
vi.mock('$lib/shell/navigation.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/shell/navigation.svelte')>()),
	leaveFor: async () => {}
}));

const KNOWN = [
	{ id: 'person-1', name: 'Wren Halloway' },
	{ id: 'person-2', name: 'Bryn Calloway' }
];

/** Three faces of the group, from the place asked for. */
function group(offset: number) {
	return {
		group: {
			id: 'pile-1',
			status: server.status,
			size: server.total,
			faces: [0, 1, 2].map((nth) => ({
				track_id: `t${offset + nth + 1}`,
				asset_id: `a${offset + nth + 1}`,
				started_ms: 0,
				ended_ms: 3000,
				picture_ms: 1200
			}))
		},
		total: server.total,
		offset
	};
}

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/faces/groups/pile-1/tracks') return server.tracks?.() ?? { track_ids: [] };
			if (path === '/faces/groups/pile-1') {
				const offset = Number(options?.query?.offset ?? 0);
				server.offsets.push(offset);
				await server.held.get(offset);
				return group(offset);
			}
			if (path === '/faces/references/strength')
				return {
					people: { 'person-1': 3, 'person-2': 40 },
					verdicts: { 'person-1': 'weak', 'person-2': 'strong' },
					target: 20,
					floor: 5
				};
			if (path === '/people') {
				const typed = String(options?.query?.prefix ?? '').toLowerCase();
				const items = KNOWN.filter((one) => one.name.toLowerCase().includes(typed));
				return { items, total: items.length };
			}
			if (path === '/faces/groups') return { groups: [], total: 0 };
			if (path === '/faces/fingerprints/offers') return { items: [] };
			if (path === '/workbench') return { queues: [] };
			return {};
		}),
		post: vi.fn(async (path: string, options?: { body?: unknown }) => {
			server.posted.push({ path, body: options?.body });
			if (server.refuses) throw new Error('down');
			const body = options?.body as { track_ids?: string[]; name?: string } | undefined;
			return {
				changed: body?.track_ids?.length ?? 1,
				skipped: 0,
				person_id: 'person-1',
				person_name: body?.name ?? 'Wren Halloway'
			};
		}),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));

import { wordsOf, type ToastWords } from '$lib/components/common/toast-pieces';
import { PRESS_HOLD_MS } from '$lib/components/common/tile-gesture.svelte';
import PileDetail from './PileDetail.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const tile = (id: string) => document.querySelector<HTMLElement>(`[data-tile-id="${id}"]`)!;
const menuRows = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
const pickedCount = () => document.querySelectorAll('[data-tile-id] .selected-check').length;
const bar = () => document.querySelector<HTMLElement>('[role="region"][aria-label="Selection"]');
const people = () => [...document.querySelectorAll<HTMLElement>('.pick .item')];

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

async function open(search = '') {
	at.url = new URL(`http://localhost/organize/faces-to-name/pile-1${search}`);
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(PileDetail, { target: host }) as Record<string, unknown>;
	await vi.waitFor(async () => {
		await settle();
		expect(tile('t1')).not.toBeNull();
	});
}

async function pick(id: string) {
	tile(id).dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
	);
	await settle();
}

function labeled(label: string): HTMLButtonElement {
	const found = document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
	if (!found) throw new Error(`no button labeled ${label}`);
	return found;
}

async function press(one: HTMLElement) {
	one.click();
	await settle();
}

/** The bar's Add as Person, and the picker's people once they are read. */
async function openThePicker() {
	const add = [...bar()!.querySelectorAll('button')].find((one) => words(one) === 'Add as Person');
	await press(add!);
	await vi.waitFor(() => expect(people().length).toBeGreaterThan(0));
}

async function choose(name: string) {
	await vi.waitFor(() => expect(people().some((one) => words(one).includes(name))).toBe(true));
	await press(people().find((one) => words(one).includes(name))!);
}

/** One verb of the page's own menu, opened to its three choices. */
async function pageMenu(verb: string) {
	labeled('More choices for these faces').dispatchEvent(
		new PointerEvent('pointerdown', { bubbles: true, button: 0 })
	);
	await vi.waitFor(() => expect(menuRows().map(words)).toContain(verb));
	const row = menuRows().find((one) => words(one) === verb)!;
	row.focus();
	row.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
	await settle();
	await vi.waitFor(() =>
		expect(menuRows().some((one) => / on this page$/.test(words(one)))).toBe(true)
	);
}

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
	said.length = 0;
	server.posted.length = 0;
	server.offsets.length = 0;
	server.total = 3;
	server.status = 'open';
	server.refuses = false;
	server.held.clear();
	server.tracks = null;
});

describe('naming the faces picked', () => {
	it('names them as the person chosen, says so, and lets go of them', async () => {
		await open();
		await pick('t1');
		await pick('t3');
		await openThePicker();

		await choose('Wren Halloway');

		expect(server.posted).toEqual([
			{
				path: '/faces/name',
				body: { track_ids: ['t1', 't3'], person_id: 'person-1', whole_group: false }
			}
		]);
		expect(said).toEqual(['2 faces have been added to Wren Halloway']);
		expect(pickedCount()).toBe(0);
		expect(server.offsets).toEqual([0, 0]);
	});

	it('says beside each name how few pictures Sift knows them from', async () => {
		await open();
		await pick('t1');
		await openThePicker();

		await vi.waitFor(() => {
			flushSync();
			expect(people().map(words).join(' | ')).toMatch(/Only 3\s+photos/);
		});
		const strong = people().find((one) => words(one).includes('Bryn Calloway'))!;
		expect(words(strong)).toMatch(/40\s+photos/);
		expect(words(strong)).not.toContain('Only');
	});

	it('creates somebody the library does not have, in the naming itself', async () => {
		await open();
		await pick('t2');
		await openThePicker();
		const box = document.querySelector<HTMLInputElement>('.pick input')!;
		box.value = 'Nadia Vance';
		box.dispatchEvent(new Event('input', { bubbles: true }));

		await choose('Create Nadia Vance');

		expect(server.posted).toEqual([
			{ path: '/faces/name', body: { track_ids: ['t2'], name: 'Nadia Vance', whole_group: false } }
		]);
		expect(said).toEqual(['That face has been added to Nadia Vance']);
	});

	it('says so when they could not be named, and keeps them picked', async () => {
		server.refuses = true;
		await open();
		await pick('t1');
		await openThePicker();

		await choose('Wren Halloway');

		expect(said).toEqual(["Sift couldn't name those faces"]);
		expect(pickedCount()).toBe(1);
	});

	it('names only the face a right-click was on', async () => {
		await open();
		tile('t2').dispatchEvent(
			new MouseEvent('contextmenu', { bubbles: true, clientX: 40, clientY: 40 })
		);
		await vi.waitFor(() => expect(menuRows().map(words)).toContain('Add as Person'));
		await press(menuRows().find((one) => words(one) === 'Add as Person')!);
		expect(pickedCount()).toBe(1);

		await choose('Wren Halloway');

		expect(server.posted.map((one) => one.body)).toEqual([
			{ track_ids: ['t2'], person_id: 'person-1', whole_group: false }
		]);
	});

	it('opens the picker over the page where the address asks for it', async () => {
		await open('?name');

		await vi.waitFor(() => expect(people().length).toBeGreaterThan(0));
		expect(pickedCount()).toBe(3);
	});
});

describe('finding the faces to name', () => {
	it('picks a face held down, and lets go of everything from the bar', async () => {
		await open();
		const face = tile('t2');
		face.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		await new Promise((done) => setTimeout(done, PRESS_HOLD_MS + 20));
		face.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, button: 0 }));
		await settle();
		expect(pickedCount()).toBe(1);

		await press(labeled('Clear selection'));

		expect(pickedCount()).toBe(0);
	});

	it('picks nothing from a press the browser took over', async () => {
		await open();
		const face = tile('t2');
		face.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		face.dispatchEvent(new PointerEvent('pointercancel', { bubbles: true }));
		await new Promise((done) => setTimeout(done, PRESS_HOLD_MS + 20));
		await settle();

		expect(pickedCount()).toBe(0);
	});

	it('turns the pages of a group longer than one', async () => {
		server.total = 200;
		await open();

		await press(labeled('Next page'));
		expect(tile('t61')).not.toBeNull();
		await press(labeled('Go to the last page'));
		expect(tile('t181')).not.toBeNull();
		await press(labeled('Previous page'));
		expect(tile('t121')).not.toBeNull();
		await press(labeled('Go to the first page'));
		expect(tile('t1')).not.toBeNull();

		await press(labeled('Go to a position'));
		const box = document.querySelector<HTMLInputElement>('input[aria-label="Go to position"]')!;
		box.value = '90';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await settle();
		expect(tile('t90')).not.toBeNull();
	});

	it('draws the page asked for last, whichever answers last', async () => {
		server.total = 200;
		await open();
		let release = () => {};
		server.held.set(60, new Promise<void>((done) => (release = done)));

		await press(labeled('Next page'));
		await press(labeled('Go to the last page'));
		expect(tile('t181')).not.toBeNull();
		release();
		await settle();

		expect(tile('t181')).not.toBeNull();
		expect(tile('t61')).toBeNull();
	});

	it("runs the page's menu over the faces picked alone", async () => {
		await open();
		await pick('t1');
		await pick('t2');

		await pageMenu('Delete');
		await press(menuRows().find((one) => words(one) === 'The 2 selected')!);

		expect(document.querySelector('[role="alertdialog"] .title')?.textContent?.trim()).toBe(
			'Delete these 2 faces?'
		);
	});

	it('says so when the faces past the page could not be read, and asks nothing', async () => {
		server.tracks = () => {
			throw new Error('down');
		};
		await open();

		await pageMenu('Delete');
		await press(menuRows().find((one) => words(one) === 'All 3 in this group')!);

		expect(said).toEqual(["Sift couldn't load the group. Try again in a moment."]);
		expect(document.querySelector('[role="alertdialog"]')).toBeNull();
	});

	it('restores a discarded group from the menu on one of its faces', async () => {
		server.status = 'ignored';
		await open();
		tile('t1').dispatchEvent(
			new MouseEvent('contextmenu', { bubbles: true, clientX: 40, clientY: 40 })
		);
		await vi.waitFor(() => expect(menuRows().map(words)).toContain('Restore'));

		await press(menuRows().find((one) => words(one) === 'Restore')!);

		expect(server.posted.map((one) => one.path)).toEqual(['/faces/groups/pile-1/restore']);
		expect(said).toEqual(['The group of 3 faces is restored']);
	});
});
