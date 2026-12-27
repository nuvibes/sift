// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Acting on one person's named faces: confirming, deleting, discarding, moving and clearing the
 * name of the faces picked or aimed at, the tab's own No, opening a face's file, and what the page
 * says when the faces cannot be read. The server's answers are faked.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { SEE_WHICH } from '$lib/people/off-files';

const at = vi.hoisted(() => ({ url: new URL('http://localhost/organize/known-people/person-1') }));
const said = vi.hoisted(() => [] as unknown[]);
const opened = vi.hoisted(() => [] as unknown[][]);
const server = vi.hoisted(() => ({
	posted: [] as { path: string; body: unknown }[],
	reads: 0,
	read: null as null | ((kind: string) => unknown),
	post: null as null | ((path: string) => unknown)
}));

let offered: { run: () => void } | undefined;

vi.mock('$app/state', () => ({
	page: {
		get url() {
			return at.url;
		},
		params: { id: 'person-1' },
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
	toasts: {
		show: (words: unknown, options?: { action?: { run: () => void } }) => {
			said.push(words);
			offered = options?.action;
		}
	}
}));
vi.mock('$lib/player/asset-view', () => ({
	openAsset: (...args: unknown[]) => opened.push(args)
}));

function face(id: string, kind: string) {
	return {
		track_id: id,
		asset_id: `asset-${id}`,
		started_ms: 1000,
		ended_ms: 4000,
		picture_ms: 2500,
		art: 'a',
		person_id: 'person-1',
		person_name: 'Wren Halloway',
		confidence: null,
		attribution: kind === 'named' ? 'matched' : kind,
		is_reference: false
	};
}

function tab(kind: string, ids: string[]) {
	return {
		items: ids.map((id) => face(id, kind)),
		total: ids.length,
		offset: 0,
		person_name: 'Wren Halloway',
		waiting: kind === 'suggested' ? ids.length : 0,
		confirmed: 0,
		matched: kind === 'named' ? ids.length : 0
	};
}

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: { attribution?: string[] } }) => {
			if (path === '/faces/groups') return { groups: [], total: 0 };
			if (!path.startsWith('/faces/identified/people/')) return { jobs: [] };
			server.reads += 1;
			const kind = options?.query?.attribution?.includes('matched') ? 'named' : 'suggested';
			return server.read ? server.read(kind) : tab(kind, ['f1', 'f2']);
		}),
		post: vi.fn(async (path: string, options?: { body?: unknown }) => {
			server.posted.push({ path, body: options?.body });
			if (server.post) return server.post(path);
			return { changed: 1, skipped: 0, decision_id: null };
		}),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));

import IdentifiedForPerson from './IdentifiedForPerson.svelte';
import { ApiError } from '$lib/api/client';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const words = (row: Element) => (row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const buttons = () => [...document.querySelectorAll<HTMLButtonElement>('button')];
const tile = (id: string) => document.querySelector<HTMLElement>(`[data-tile-id="${id}"]`)!;
const menuRows = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

async function open(show = 'suggested') {
	at.url = new URL(`http://localhost/organize/known-people/person-1?show=${show}`);
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(IdentifiedForPerson, { target: host }) as Record<string, unknown>;
	await vi.waitFor(async () => {
		await settle();
		expect(document.querySelector('.bone')).toBeNull();
		expect(server.reads).toBeGreaterThan(0);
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
		...document.querySelectorAll<HTMLButtonElement>(
			'[role="dialog"] button, [role="alertdialog"] button'
		)
	].find((one) => words(one) === name);
	if (!found) throw new Error(`no ${name} in the dialog`);
	return found;
}

const ownGroup = () =>
	[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')].find((one) =>
		words(one).startsWith('A new group')
	)!;

const dialogTitle = () =>
	document
		.querySelector('[role="dialog"] .title, [role="alertdialog"] .title')
		?.textContent?.trim();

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

const paths = () => server.posted.map((one) => one.path);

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
	server.posted.length = 0;
	server.reads = 0;
	server.read = null;
	server.post = null;
});

describe('pressing a face', () => {
	it('opens its file at the moment of the picture pressed', async () => {
		await open();

		tile('f1').click();
		await settle();

		expect(opened).toEqual([['asset-f1', [], 2500]]);
	});

	it('picks it instead with Ctrl held, and opens nothing', async () => {
		await open();

		await pick('f1');

		expect(opened).toEqual([]);
		expect(button('Confirm name').disabled).toBe(false);
	});
});

describe('the bar over the faces picked', () => {
	it('confirms the name on the one picked, says so, and reads the faces again', async () => {
		await open();
		await pick('f2');
		const before = server.reads;

		button('Confirm name').click();
		await settle();

		expect(server.posted).toEqual([{ path: '/faces/accept', body: { track_ids: ['f2'] } }]);
		expect(said).toContain('That face is confirmed');
		expect(server.reads).toBeGreaterThan(before);
	});

	it('counts the faces confirmed when there are several', async () => {
		server.post = () => ({ changed: 2, skipped: 0 });
		await open();
		await pick('f1');
		await pick('f2');

		button('Confirm name').click();
		await settle();

		expect(server.posted[0].body).toEqual({ track_ids: ['f1', 'f2'] });
		expect(said).toContain('2 faces are confirmed');
	});

	it('says so when the faces could not be confirmed', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();
		await pick('f1');

		button('Confirm name').click();
		await settle();

		expect(said).toContain("Those faces couldn't be confirmed");
	});

	it('asks before deleting, and deletes the faces picked once told to', async () => {
		server.post = () => ({ changed: 2, skipped: 0 });
		await open();
		await pick('f1');
		await pick('f2');

		button('Delete').click();
		await settle();
		expect(dialogTitle()).toBe('Delete these 2 faces?');
		expect(server.posted).toEqual([]);

		dialogButton('Delete permanently').click();
		await settle();

		expect(server.posted).toEqual([{ path: '/faces/remove', body: { track_ids: ['f1', 'f2'] } }]);
		expect(said).toContain('2 faces have been deleted');
	});

	it('says so when the faces could not be deleted', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();
		await pick('f1');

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

		await inMenuOf('f1', 'Discard');
		expect(dialogTitle()).toBe('Discard these faces?');
		dialogButton('Discard').click();
		await settle();

		expect(server.posted).toEqual([{ path: '/faces/set-aside', body: { track_ids: ['f1'] } }]);
		expect(said).toContain('That face has been discarded');
	});

	it('says so when the face could not be discarded', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();

		await inMenuOf('f1', 'Discard');
		dialogButton('Discard').click();
		await settle();

		expect(said).toContain("Those faces couldn't be discarded");
	});

	it('clears her name from the face aimed at, in her name', async () => {
		await open();

		await inMenuOf('f2', 'Clear the name');
		expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain(
			"Sift won't suggest Wren Halloway for this face again. Nothing is deleted and no file is touched."
		);
		dialogButton('Clear the name Wren Halloway').click();
		await settle();

		expect(server.posted).toEqual([
			{ path: '/faces/f2/reject', body: expect.objectContaining({ person_id: 'person-1' }) }
		]);
		expect(said).toContain('Name cleared');
	});

	it('takes back every name one press cleared, the last first, and reads the tab again', async () => {
		server.post = (path: string) =>
			path.endsWith('/undo')
				? { undone: true, put_back: 1, of: 1 }
				: { changed: 1, decision_id: `no-${path.split('/')[2]}` };
		await open();
		await pick('f1');
		await pick('f2');
		await inMenuOf('f2', 'Clear the name');
		dialogButton('Clear the name Wren Halloway').click();
		await settle();
		expect(said).toContainEqual(['2 names cleared', ...SEE_WHICH]);
		server.posted.length = 0;
		const reads = server.reads;

		offered?.run();
		await settle();

		expect(server.posted.map((one) => one.path)).toEqual([
			'/workbench/decisions/no-f2/undo',
			'/workbench/decisions/no-f1/undo'
		]);
		expect(server.reads).toBe(reads + 1);
		expect(said.at(-1)).toEqual([
			'2 names are back on ',
			{ text: 'Wren Halloway', kind: 'person', id: 'person-1' }
		]);
	});

	it('titles the question for the one face the menu was opened on', async () => {
		await open();

		await inMenuOf('f2', 'Clear the name');

		expect(dialogTitle()).toBe('Clear this name?');
	});

	it('says so when the name could not be cleared', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();

		await inMenuOf('f2', 'Clear the name');
		dialogButton('Clear the name Wren Halloway').click();
		await settle();

		expect(said).toContain("Those names couldn't be cleared");
	});

	it('moves the face aimed at into a group of its own', async () => {
		server.post = () => ({ changed: 1, skipped: 0 });
		await open();

		await inMenuOf('f1', 'Move to another group');
		expect(dialogTitle()).toBe('Where should 1 face go?');
		ownGroup().click();
		await settle();
		dialogButton('Move 1 face').click();
		await settle();

		expect(server.posted).toEqual([
			{ path: '/faces/move', body: expect.objectContaining({ track_ids: ['f1'] }) }
		]);
		expect(said).toContain('That face is in a new group now');
	});

	it('says so when the face could not be moved', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();

		await inMenuOf('f1', 'Move to another group');
		ownGroup().click();
		await settle();
		dialogButton('Move 1 face').click();
		await settle();

		expect(said).toContain("Those faces couldn't be moved");
	});
});

describe('the tab line', () => {
	it('confirms the whole page with its Yes when nothing is picked', async () => {
		server.post = () => ({ changed: 2, skipped: 0, decision_id: null });
		await open();

		button('Yes (2)').click();
		await settle();

		expect(server.posted).toEqual([
			{
				path: '/faces/look-alikes/person-1/confirm',
				body: { scope: 'page', track_ids: ['f1', 'f2'] }
			}
		]);
	});

	it('counts only the faces picked on its Yes once some are', async () => {
		await open();
		await pick('f1');

		expect(buttons().some((one) => words(one) === 'Yes (1)')).toBe(true);
	});

	it('says so when the tab could not be answered', async () => {
		server.post = () => {
			throw new Error('down');
		};
		await open();

		button('Yes (2)').click();
		await settle();

		expect(said).toContain("Those faces couldn't be confirmed");
	});

	it('asks before a No to the page, then takes her name off those faces with a way back', async () => {
		server.post = () => ({ changed: 2, skipped: 0, decision_id: 'd1' });
		await open();

		const door = buttons().find(
			(one) => one.getAttribute('aria-label') === 'More choices for these faces'
		)!;
		door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		await vi.waitFor(() => expect(menuRows().map(words)).toContain('No'), { timeout: 5000 });
		const no = menuRows().find((one) => words(one) === 'No')!;
		no.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }));
		no.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, button: 0 }));
		no.click();
		await vi.waitFor(() => expect(menuRows().map(words)).toContain('All 2 on this page'), {
			timeout: 5000
		});
		menuRows()
			.find((one) => words(one) === 'All 2 on this page')
			?.click();
		await settle();

		expect(dialogTitle()).toBe('Clear the name from 2 faces?');
		expect(server.posted).toEqual([]);
		dialogButton('Clear the name Wren Halloway').click();
		await settle();

		expect(server.posted).toEqual([
			{
				path: '/faces/look-alikes/person-1/reject',
				body: { scope: 'page', track_ids: ['f1', 'f2'] }
			}
		]);
		expect(said).toContainEqual([
			'2 faces marked as not ',
			{ kind: 'person', id: 'person-1', text: 'Wren Halloway' }
		]);
	});

	it('greys its No over the named faces until some are picked, and says what to do first', async () => {
		await open('named');
		expect(buttons().some((one) => words(one).startsWith('Yes ('))).toBe(false);

		const no = button('Not Wren');
		expect(no.disabled).toBe(true);
		no.closest('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent).toContain(
				'Select at least one first.'
			);
		});
		no.click();
		await settle();

		expect(dialogTitle()).toBeUndefined();
		expect(server.posted).toEqual([]);
	});

	it('takes the name off the named faces picked, and only those, after asking', async () => {
		server.post = () => ({ changed: 1, skipped: 0, decision_id: 'd1' });
		await open('named');
		await pick('f2');

		button('Not Wren (1)').click();
		await settle();
		expect(dialogTitle()).toBe('Clear the name from this face?');
		expect(server.posted).toEqual([]);
		dialogButton('Clear the name Wren Halloway').click();
		await settle();

		expect(server.posted).toEqual([
			{
				path: '/faces/people/person-1/reject-named',
				body: { scope: 'picked', track_ids: ['f2'] }
			}
		]);
		expect(offered).toBeDefined();
		expect(button('Not Wren').disabled).toBe(true);
	});

	it('still offers the page behind the arrow with nothing picked, asking first', async () => {
		server.post = () => ({ changed: 2, skipped: 0, decision_id: 'd1' });
		await open('named');

		const door = buttons().find(
			(one) => one.getAttribute('aria-label') === 'More choices for these faces'
		)!;
		door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		await vi.waitFor(() => expect(menuRows()).toHaveLength(3), { timeout: 5000 });
		menuRows()[0].click();
		await settle();
		expect(dialogTitle()).toBe('Clear the name from 2 faces?');
		expect(server.posted).toEqual([]);
		dialogButton('Clear the name Wren Halloway').click();
		await settle();

		expect(server.posted).toEqual([
			{
				path: '/faces/people/person-1/reject-named',
				body: { scope: 'page', track_ids: ['f1', 'f2'] }
			}
		]);
		expect(offered).toBeDefined();
	});

	it('refuses every named face without naming one, behind the arrow', async () => {
		await open('named');

		const door = buttons().find(
			(one) => one.getAttribute('aria-label') === 'More choices for these faces'
		)!;
		door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		await vi.waitFor(() => expect(menuRows()).toHaveLength(3), { timeout: 5000 });
		expect(menuRows().map(words)).toEqual([
			'All 2 on this page',
			'Nothing is selected',
			'All 2 in this tab'
		]);
		menuRows()[2].click();
		await settle();
		dialogButton('Clear the name Wren Halloway').click();
		await settle();

		expect(server.posted).toEqual([
			{ path: '/faces/people/person-1/reject-named', body: { scope: 'all' } }
		]);
	});

	it('says a long No has started, with no Undo yet, and keeps the buttons busy', async () => {
		server.post = () => ({ changed: 6104, skipped: 0, decision_id: null, running: true });
		await open('named');
		await pick('f2');

		button('Not Wren (1)').click();
		await settle();
		dialogButton('Clear the name Wren Halloway').click();
		await settle();

		expect(said.at(-1)).toEqual([
			'Marking 6,104 faces as not ',
			{ text: 'Wren Halloway', kind: 'person', id: 'person-1' }
		]);
		expect(offered).toBeUndefined();
		expect(buttons().map(words)).toContain('Answering\u2026');
	});

	it('asks nobody to confirm a named face, in the bar or in the menu', async () => {
		await open('named');
		await pick('f1');

		const bar = document.querySelector('[role="region"][aria-label="Selection"]')!;
		const named = [...bar.querySelectorAll('button')].map(words);
		expect(named).not.toContain('Confirm name');
		expect(named).toContain('Clear the name');
		await inMenuOf('f1', 'Clear the name');
		expect(menuRows().map(words)).not.toContain('Confirm name');
	});
});

describe('when the faces cannot be shown', () => {
	it('says they have moved when the person is gone', async () => {
		server.read = () => {
			throw new ApiError(404, 'gone');
		};
		await open();

		expect(document.body.textContent).toContain('These faces have moved');
	});

	it('says they could not be loaded on any other failure', async () => {
		server.read = () => {
			throw new ApiError(500, 'broken');
		};
		await open();

		expect(document.body.textContent).toContain("Those faces couldn't be loaded");
	});

	it('says she is up to date on an empty tab of guesses', async () => {
		server.read = (kind) => tab(kind, []);
		await open();

		expect(document.body.textContent).toContain('Up to date');
	});

	it('says none yet on an empty wall of named faces, with its sentence', async () => {
		server.read = (kind) => tab(kind, []);
		await open('named');

		expect(document.body.textContent).toContain('Faces recognized as this person appear here.');
	});
});
