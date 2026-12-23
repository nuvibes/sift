// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Acting on one group of faces: deleting, discarding and moving the faces picked or aimed at, the
 * way back for a discarded group, the facial fingerprints question, the picking keys, opening a
 * face's file, and what the page says when the group cannot be read. The server's answers are
 * faked.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const said = vi.hoisted(() => [] as unknown[]);
const opened = vi.hoisted(() => [] as unknown[][]);
const left = vi.hoisted(() => [] as string[]);
const server = vi.hoisted(() => ({
	posted: [] as { path: string; body: unknown }[],
	status: 'open',
	ids: ['t1', 't2', 't3'],
	offers: [] as unknown[],
	read: null as null | (() => unknown),
	post: null as null | ((path: string) => unknown)
}));

vi.mock('$app/state', () => ({
	page: {
		url: new URL('http://localhost/organize/faces-to-name/pile-1'),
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
vi.mock('$lib/player/asset-view', () => ({
	openAsset: (...args: unknown[]) => opened.push(args)
}));
vi.mock('$lib/shell/navigation.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/shell/navigation.svelte')>()),
	leaveFor: async (href: string) => void left.push(href)
}));

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string) => {
			if (path === '/workbench') return { queues: [] };
			if (path === '/faces/fingerprints/offers') return { items: server.offers };
			if (path === '/faces/groups/pile-1/tracks') return { track_ids: server.ids };
			if (path === '/faces/groups/pile-1') {
				if (server.read) return server.read();
				return {
					group: {
						id: 'pile-1',
						status: server.status,
						size: server.ids.length,
						faces: server.ids.map((id) => ({
							track_id: id,
							asset_id: `a-${id}`,
							started_ms: 0,
							ended_ms: 3000,
							picture_ms: 1200
						}))
					},
					total: server.ids.length,
					offset: 0
				};
			}
			if (path === '/faces/groups') return { groups: [], total: 0 };
			return {};
		}),
		post: vi.fn(async (path: string, options?: { body?: unknown }) => {
			server.posted.push({ path, body: options?.body });
			if (server.post) return server.post(path);
			return { changed: 1, skipped: 0 };
		}),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));

import { wordsOf, type ToastWords } from '$lib/components/common/toast-pieces';
import { heldBoard } from '$lib/organize/organize.svelte';
import PileDetail from './PileDetail.svelte';
import { ApiError } from '$lib/api/client';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const words = (row: Element) => (row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const buttons = () => [...document.querySelectorAll<HTMLButtonElement>('button')];
const tile = (id: string) => document.querySelector<HTMLElement>(`[data-tile-id="${id}"]`)!;
const menuRows = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
const paths = () => server.posted.map((one) => one.path);

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

async function open() {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(PileDetail, { target: host }) as Record<string, unknown>;
	await vi.waitFor(async () => {
		await settle();
		expect(document.querySelector('.bone')).toBeNull();
	});
	await settle();
}

async function pick(id: string) {
	tile(id).dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
	);
	await settle();
}

function button(name: string): HTMLButtonElement {
	const found = buttons().find((one) => words(one) === name);
	if (!found) throw new Error(`no button named ${name}: ${buttons().map(words).join(' | ')}`);
	return found;
}

function dialogButton(name: string): HTMLButtonElement {
	const found = [
		...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')
	].find((one) => words(one).startsWith(name));
	if (!found) throw new Error(`no ${name} in the dialog`);
	return found;
}

const dialogTitle = () =>
	document.querySelector('[role="alertdialog"] .title')?.textContent?.trim();

async function inMenuOf(id: string, row: string) {
	tile(id).dispatchEvent(
		new MouseEvent('contextmenu', { bubbles: true, clientX: 40, clientY: 40 })
	);
	await vi.waitFor(() => expect(menuRows().map(words)).toContain(row), { timeout: 5000 });
	menuRows()
		.find((one) => words(one) === row)
		?.click();
	await settle();
}

function key(init: KeyboardEventInit) {
	window.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }));
	flushSync();
}

const pickedCount = () => document.querySelectorAll('[data-tile-id] .selected-check').length;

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
	opened.length = 0;
	left.length = 0;
	server.posted.length = 0;
	server.status = 'open';
	server.ids = ['t1', 't2', 't3'];
	server.offers = [];
	server.read = null;
	server.post = null;
});

describe('pressing a face', () => {
	it('opens its file at the moment of the picture pressed', async () => {
		await open();

		tile('t2').click();
		await settle();

		expect(opened).toEqual([['a-t2', [], 1200]]);
	});

	it('lets go of everything picked on Escape', async () => {
		await open();
		await pick('t1');
		await pick('t2');
		expect(pickedCount()).toBe(2);

		key({ key: 'Escape' });

		expect(pickedCount()).toBe(0);
	});

	it('takes back the last face picked on Ctrl+Z, and picks it again on Ctrl+Shift+Z', async () => {
		await open();
		await pick('t1');
		await pick('t2');

		key({ key: 'z', ctrlKey: true });
		expect(pickedCount()).toBe(1);

		key({ key: 'Z', ctrlKey: true, shiftKey: true });
		expect(pickedCount()).toBe(2);
	});
});

describe('deleting faces', () => {
	it('asks first, deletes the faces picked, says how many and reads the group again', async () => {
		server.post = () => ({ changed: 2, skipped: 0 });
		await open();
		await pick('t1');
		await pick('t3');

		button('Delete').click();
		await settle();
		expect(dialogTitle()).toBe('Delete these 2 faces?');
		expect(server.posted).toEqual([]);
		dialogButton('Delete permanently').click();
		await settle();

		expect(server.posted).toEqual([{ path: '/faces/remove', body: { track_ids: ['t1', 't3'] } }]);
		expect(said).toContain('2 faces have been deleted');
		expect(left).toEqual([]);
	});

	it('goes back to the tab once the group is empty', async () => {
		await open();
		await pick('t1');
		server.ids = [];

		button('Delete').click();
		await settle();
		dialogButton('Delete permanently').click();
		await settle();

		expect(said).toContain('That face has been deleted');
		expect(left).toEqual(['/organize/faces-to-name']);
	});

	it('says so when the faces could not be deleted', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();
		await pick('t1');

		button('Delete').click();
		await settle();
		dialogButton('Delete permanently').click();
		await settle();

		expect(said).toContain("Those faces couldn't be deleted");
	});
});

describe('the menu on one face', () => {
	it('discards the face aimed at after asking', async () => {
		await open();

		await inMenuOf('t2', 'Discard');
		expect(dialogTitle()).toBe('Discard this face?');
		dialogButton('Discard').click();
		await settle();

		expect(server.posted).toEqual([{ path: '/faces/set-aside', body: { track_ids: ['t2'] } }]);
		expect(said).toContain('That face has been discarded');
	});

	it('says so when the face could not be discarded', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();

		await inMenuOf('t2', 'Discard');
		dialogButton('Discard').click();
		await settle();

		expect(said).toContain("Those faces couldn't be discarded");
	});

	it('moves the face aimed at into a group of its own', async () => {
		await open();

		await inMenuOf('t1', 'Move to another group');
		expect(dialogTitle()).toBe('Where should 1 face go?');
		dialogButton('A new group').click();
		await settle();
		dialogButton('Move 1 face').click();
		await settle();

		expect(server.posted).toEqual([
			{ path: '/faces/move', body: expect.objectContaining({ track_ids: ['t1'] }) }
		]);
		expect(said).toContain('That face is in a new group now');
	});

	it('says so when the face could not be moved', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();

		await inMenuOf('t1', 'Move to another group');
		dialogButton('A new group').click();
		await settle();
		dialogButton('Move 1 face').click();
		await settle();

		expect(said).toContain("Those faces couldn't be moved");
	});
});

describe('a discarded group', () => {
	it('offers Restore instead of naming, and goes back to the tab once restored', async () => {
		server.status = 'ignored';
		const recount = vi.spyOn(heldBoard, 'recount');
		await open();
		expect(buttons().some((one) => words(one) === 'Add as person')).toBe(false);

		button('Restore').click();
		await settle();

		expect(paths()).toEqual(['/faces/groups/pile-1/restore']);
		// The tabs it moved between are counted again.
		expect(recount).toHaveBeenCalledWith('faces-to-name');
		expect(said).toContain('The group of 3 faces is restored');
		expect(left).toEqual(['/organize/faces-to-name']);
	});

	it('stays when the group could not be restored, and says so', async () => {
		server.status = 'ignored';
		server.post = () => {
			throw new Error('down');
		};
		await open();

		button('Restore').click();
		await settle();

		expect(said).toContain("The group of 3 faces couldn't be restored");
		expect(left).toEqual([]);
	});
});

describe('a group that looks like somebody in a facial fingerprints file', () => {
	const offer = {
		entry_id: 'e1',
		pile_id: 'pile-1',
		name: 'Fenn Marchetti',
		source: null,
		faces: 0,
		confirmed: null
	};

	it('asks whether to create the person, and says who they are once created', async () => {
		server.offers = [offer];
		server.post = () => ({ person_id: 'person-9' });
		await open();
		expect(document.body.textContent).toContain(
			'This group looks like Fenn Marchetti, from a facial fingerprints file.'
		);

		button('Create a person').click();
		await settle();

		expect(paths()).toEqual(['/faces/fingerprints/e1/person']);
		const link = [...document.querySelectorAll('a')].find(
			(one) => one.textContent === 'Fenn Marchetti'
		);
		expect(link?.closest('p')?.textContent).toContain('is now in People');
		expect(buttons().some((one) => words(one) === 'Create a person')).toBe(false);
	});

	it('asks about somebody here of that name, and says whom the faces went to', async () => {
		server.offers = [offer];
		let presses = 0;
		server.post = () => {
			presses += 1;
			if (presses > 1) return { person_id: 'person-3' };
			throw new ApiError(409, 'taken', 'taken', undefined, false, false, {
				people: [{ id: 'person-3', name: 'Fenn Marchetti', files: 4 }]
			});
		};
		await open();

		button('Create a person').click();
		await settle();
		dialogButton('Add to Fenn Marchetti').click();
		await settle();

		expect(server.posted.map((one) => one.body)).toEqual([undefined, { join: 'person-3' }]);
		expect(document.querySelector('.offer')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'Added these faces to Fenn Marchetti'
		);
	});

	it('keeps asking the group when the question is canceled', async () => {
		server.offers = [offer];
		server.post = () => {
			throw new ApiError(409, 'taken', 'taken', undefined, false, false, {
				people: [{ id: 'person-3', name: 'Fenn Marchetti', files: 4 }]
			});
		};
		await open();

		button('Create a person').click();
		await settle();
		dialogButton('Cancel').click();
		await settle();

		expect(said).toEqual([]);
		expect(button('Create a person').disabled).toBe(false);
	});

	it('says so when the person could not be created, and keeps asking', async () => {
		server.offers = [offer];
		server.post = () => {
			throw new Error('down');
		};
		await open();

		button('Create a person').click();
		await settle();

		expect(said).toContain("That person couldn't be created");
		expect(buttons().some((one) => words(one) === 'Create a person')).toBe(true);
	});
});

describe('when the group cannot be shown', () => {
	it('says it is not there any more when it has gone', async () => {
		server.read = () => {
			throw new ApiError(404, 'gone');
		};
		await open();

		expect(document.body.textContent).toContain(
			'This group has been named, discarded or regrouped since this page was opened.'
		);
	});

	it('says it could not be loaded on any other failure', async () => {
		server.read = () => {
			throw new ApiError(500, 'broken');
		};
		await open();

		expect(document.body.textContent).toContain("Sift couldn't load this group.");
	});
});
