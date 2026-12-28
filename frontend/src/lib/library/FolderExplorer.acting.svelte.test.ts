/* Acting on folders from the explorer: creating, renaming, deleting and hiding one, the count under
 * a folder on the way past, and the orders that need the folders' facts. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import FolderExplorer from './FolderExplorer.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const FOLDERS = {
	folders: [
		{ id: 'top-1', root_id: 'r1', parent_id: null, name: 'Videos', rel_path: '' },
		{ id: 'inner-1', root_id: 'r1', parent_id: 'top-1', name: 'Holidays', rel_path: 'Holidays' },
		{ id: 'inner-2', root_id: 'r1', parent_id: 'top-1', name: 'Archive', rel_path: 'Archive' },
		{ id: 'inner-3', root_id: 'r1', parent_id: 'top-1', name: 'Marram', rel_path: 'Marram' }
	]
};

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'content-type': 'application/json' }
	});
}

interface Sent {
	method: string;
	path: string;
	body: unknown;
}

/** The tree, and whatever a test answers on top of it; every request kept as it was sent. */
function serving(answers: Record<string, (sent: Sent) => Response> = {}) {
	const sent: Sent[] = [];
	globalThis.fetch = vi.fn(async (url: URL | RequestInfo, init?: RequestInit) => {
		const path = new URL(String(url), 'http://sift.test').pathname.replace(/^\/api/, '');
		const one = {
			method: (init?.method ?? 'GET').toUpperCase(),
			path,
			body: init?.body ? JSON.parse(String(init.body)) : undefined
		};
		sent.push(one);
		const answer = answers[`${one.method} ${path}`];
		if (answer) return answer(one);
		if (path.endsWith('/library/folders')) return json(FOLDERS);
		if (path.endsWith('/photo-sets/zips')) return json({ zips: [] });
		if (path.endsWith('/assets')) return json({ items: [], total: 0 });
		if (path.endsWith('/properties')) return json({ detail: 'gone' }, 404);
		return json({});
	}) as unknown as typeof fetch;
	return sent;
}

async function settle(times = 6) {
	for (let round = 0; round < times; round += 1) {
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}
}

const shown = () => [...host.querySelectorAll('.what')].map((one) => one.textContent?.trim());
const words = (row: Element) => (row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const menuRows = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];

async function pressInMenuOf(name: string, row: string) {
	const triggers = [...host.querySelectorAll('[data-context-menu-trigger]')].filter((one) =>
		one.textContent?.includes(name)
	);
	triggers
		.at(-1)
		?.querySelector('button')
		?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: 40, clientY: 40 }));
	await vi.waitFor(() => expect(menuRows().map(words)).toContain(row), { timeout: 5000 });
	menuRows()
		.find((one) => words(one) === row)
		?.click();
	await settle();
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

async function type(text: string) {
	const box = document.querySelector<HTMLInputElement>('[role="dialog"] input')!;
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await settle(1);
}

async function open(props: Record<string, unknown> = { here: 'top-1' }) {
	mounted = mount(FolderExplorer, { target: host, props });
	await settle();
}

const said = () => vi.mocked(toasts.show).mock.calls.map(([message]) => message);

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
	vi.spyOn(toasts, 'show').mockImplementation(() => 0 as never);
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
	session.viewer = undefined;
	globalThis.fetch = originalFetch;
	vi.restoreAllMocks();
});

describe('creating a folder', () => {
	it('creates it inside the folder open, under the typed name, and reads the tree again', async () => {
		const sent = serving();
		await open();
		(mounted as unknown as { newFolder: () => void }).newFolder();
		await settle();
		await type('Dunes');
		const reads = sent.filter((one) => one.path === '/library/folders').length;

		dialogButton('Create').click();
		await settle();

		expect(sent).toContainEqual({
			method: 'POST',
			path: '/library/folders',
			body: { parent_id: 'top-1', name: 'Dunes' }
		});
		expect(sent.filter((one) => one.path === '/library/folders').length).toBeGreaterThan(reads + 1);
		expect(document.querySelector('[role="dialog"]')).toBeNull();
	});

	it("draws the server's refusal under the name and keeps the dialog open", async () => {
		serving({
			'POST /library/folders': () => json({ detail: 'A folder called Dunes is already here.' }, 409)
		});
		await open();
		(mounted as unknown as { newFolder: () => void }).newFolder();
		await settle();
		await type('Dunes');

		dialogButton('Create').click();
		await settle();

		expect(document.querySelector('[role="dialog"]')?.textContent).toContain(
			'A folder called Dunes is already here.'
		);
	});

	it('asks for a folder to be opened first at the top of the tree', async () => {
		const sent = serving();
		await open({ here: null });
		(mounted as unknown as { newFolder: () => void }).newFolder();
		await settle();
		await type('Dunes');

		dialogButton('Create').click();
		await settle();

		expect(document.querySelector('[role="dialog"]')?.textContent).toContain(
			'Open the folder you want the new folder in first, then press Create folder again.'
		);
		expect(sent.some((one) => one.method === 'POST')).toBe(false);
	});

	it('cannot be created under an empty name', async () => {
		serving();
		await open();
		(mounted as unknown as { newFolder: () => void }).newFolder();
		await settle();
		await type('   ');

		expect(dialogButton('Create').disabled).toBe(true);
	});

	it('is let go with Cancel', async () => {
		serving();
		await open();
		(mounted as unknown as { newFolder: () => void }).newFolder();
		await settle();

		dialogButton('Cancel').click();
		await settle();

		expect(document.querySelector('[role="dialog"]')).toBeNull();
	});
});

describe('renaming a folder', () => {
	it('opens on the current name and sends the new one', async () => {
		const sent = serving();
		await open();

		await pressInMenuOf('Holidays', 'Rename');
		expect(document.querySelector<HTMLInputElement>('[role="dialog"] input')?.value).toBe(
			'Holidays'
		);
		await type('Summers');
		dialogButton('Rename').click();
		await settle();

		expect(sent).toContainEqual({
			method: 'PATCH',
			path: '/library/folders/inner-1',
			body: { name: 'Summers' }
		});
	});
});

describe('deleting a folder', () => {
	it('asks for the copies on disk only when the warning opens', async () => {
		serving({
			'GET /library/folders/inner-1/properties': () =>
				json({ file_count: 12, copies_on_disk: null, folder_count: 2, size_bytes: 2048 })
		});
		await open();
		const asked = () =>
			vi
				.mocked(globalThis.fetch)
				.mock.calls.map(([url]) => String(url))
				.filter((url) => url.includes('/properties'));

		host
			.querySelector('[data-tile-id="inner-1"]')!
			.dispatchEvent(new MouseEvent('pointermove', { bubbles: true }));
		await settle();
		expect(asked()).toHaveLength(1);
		expect(asked()[0]).not.toContain('copies');

		await pressInMenuOf('Holidays', 'Delete');
		await vi.waitFor(() => expect(asked().at(-1)).toContain('copies=true'));
		expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain(
			'This deletes the folder and every file Sift has indexed inside it from your disk.'
		);
	});

	it('names how much is in it, and says what was deleted', async () => {
		const sent = serving({
			'GET /library/folders/inner-1/properties': () =>
				json({ file_count: 12, copies_on_disk: 12, folder_count: 2, size_bytes: 2048 }),
			'DELETE /folders/inner-1': () => json({ files: 12, copies: 12, left_behind: false })
		});
		await open();

		await pressInMenuOf('Holidays', 'Delete');
		await vi.waitFor(() =>
			expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain(
				'This deletes 12 files and 2 folders from your disk.'
			)
		);
		dialogButton('Delete').click();
		await settle();

		expect(sent.some((one) => one.method === 'DELETE' && one.path === '/folders/inner-1')).toBe(
			true
		);
		expect(said()).toContain('Deleted Holidays and the 12 files in it');
	});

	it('says the one file in it', async () => {
		serving({ 'DELETE /folders/inner-1': () => json({ files: 1, copies: 1, left_behind: false }) });
		await open();

		await pressInMenuOf('Holidays', 'Delete');
		dialogButton('Delete').click();
		await settle();

		expect(said()).toContain('Deleted Holidays and the one file in it');
	});

	it('says the folder stays on the disk when it holds what Sift does not index', async () => {
		serving({ 'DELETE /folders/inner-1': () => json({ files: 3, copies: 3, left_behind: true }) });
		await open();

		await pressInMenuOf('Holidays', 'Delete');
		dialogButton('Delete').click();
		await settle();

		expect(said()).toContain(
			"Deleted 3 files from Holidays. The folder is still on your disk because it holds something Sift doesn't index."
		);
	});

	it('says a large folder is being deleted, and where the task is', async () => {
		serving({
			'DELETE /folders/inner-1': () =>
				json({ files: 6000, copies: 6000, directories: 0, left_behind: false, job_id: 'task-1' })
		});
		await open();

		await pressInMenuOf('Holidays', 'Delete');
		dialogButton('Delete').click();
		await settle();

		expect(said()).toContain(
			'Deleting Holidays and the 6,000 files in it. Activity shows the task.'
		);
		expect(said()).not.toContain('Deleted Holidays');
	});

	it('counts the copies where a file in it is stored more than once, asked and answered', async () => {
		let answer: object = { files: 2, copies: 3, directories: 1, left_behind: false };
		serving({
			'GET /library/folders/inner-1/properties': () =>
				json({ file_count: 2, copies_on_disk: 3, folder_count: 0, size_bytes: 2048 }),
			'DELETE /folders/inner-1': () => json(answer)
		});
		await open();
		const press = async () => {
			await pressInMenuOf('Holidays', 'Delete');
			await vi.waitFor(() =>
				expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain(
					'This deletes 3 copies of 2 files from your disk.'
				)
			);
			dialogButton('Delete').click();
			await settle();
		};

		await press();
		expect(said()).toContain('Deleted Holidays and the 3 copies of 2 files in it');
		answer = { ...answer, left_behind: true };
		await press();
		expect(said()).toContain(
			"Deleted 3 copies of 2 files from Holidays. The folder is still on your disk because it holds something Sift doesn't index."
		);
		answer = { ...answer, job_id: 'task-1' };
		await press();
		expect(said()).toContain(
			'Deleting Holidays and the 3 copies of 2 files in it. Activity shows the task.'
		);
	});

	it("says the server's refusal", async () => {
		serving({
			'DELETE /folders/inner-1': () => json({ detail: 'Sift cannot write to that folder.' }, 403)
		});
		await open();

		await pressInMenuOf('Holidays', 'Delete');
		dialogButton('Delete').click();
		await settle();

		expect(said()).toContain('Sift cannot write to that folder.');
	});
});

describe('hiding a folder', () => {
	it('puts the folder in the vault and reads the tree again', async () => {
		const sent = serving();
		await open();
		const reads = sent.filter((one) => one.path === '/library/folders').length;

		await pressInMenuOf('Holidays', 'Hide');

		expect(sent).toContainEqual({
			method: 'PUT',
			path: '/folders/inner-1/vault',
			body: { vault: true }
		});
		await vi.waitFor(() =>
			expect(sent.filter((one) => one.path === '/library/folders').length).toBeGreaterThan(reads)
		);
	});
});

describe('how much is under a folder, on the way past', () => {
	const tile = (name: string) =>
		[...host.querySelectorAll<HTMLElement>('[data-tile-id]')].find((one) =>
			one.textContent?.includes(name)
		)!;

	it('is asked once, the first time a pointer crosses it', async () => {
		const sent = serving({
			'GET /library/folders/inner-1/properties': () =>
				json({ file_count: 4, copies_on_disk: 4, folder_count: 0, size_bytes: 10 })
		});
		await open();

		tile('Holidays').dispatchEvent(new MouseEvent('pointermove', { bubbles: true }));
		tile('Holidays').dispatchEvent(new MouseEvent('pointermove', { bubbles: true }));
		await settle();

		expect(sent.filter((one) => one.path === '/library/folders/inner-1/properties')).toHaveLength(
			1
		);
	});
});

describe('the orders that need the folders facts', () => {
	const facts = (folders: unknown[]) => ({
		'GET /library/folders/facts': () => json({ folders })
	});

	it('puts the largest first, and breaks a tie by name', async () => {
		serving(
			facts([
				{ id: 'inner-1', file_count: 5, newest_at: null },
				{ id: 'inner-2', file_count: 9, newest_at: null },
				{ id: 'inner-3', file_count: 5, newest_at: null }
			])
		);
		await open({ here: 'top-1', sort: 'largest' });

		expect(shown()).toEqual(['Archive', 'Holidays', 'Marram']);
	});

	it('puts the smallest first', async () => {
		serving(
			facts([
				{ id: 'inner-1', file_count: 5, newest_at: null },
				{ id: 'inner-2', file_count: 9, newest_at: null },
				{ id: 'inner-3', file_count: 1, newest_at: null }
			])
		);
		await open({ here: 'top-1', sort: 'smallest' });

		expect(shown()).toEqual(['Marram', 'Holidays', 'Archive']);
	});

	it('puts the newest first and a folder with no files last', async () => {
		serving(
			facts([
				{ id: 'inner-1', file_count: 5, newest_at: 100 },
				{ id: 'inner-2', file_count: 9, newest_at: null },
				{ id: 'inner-3', file_count: 1, newest_at: 300 }
			])
		);
		await open({ here: 'top-1', sort: 'newest' });

		expect(shown()).toEqual(['Marram', 'Holidays', 'Archive']);
	});

	it('puts the oldest first', async () => {
		serving(
			facts([
				{ id: 'inner-1', file_count: 5, newest_at: 100 },
				{ id: 'inner-2', file_count: 9, newest_at: 100 },
				{ id: 'inner-3', file_count: 1, newest_at: 300 }
			])
		);
		await open({ here: 'top-1', sort: 'oldest' });

		expect(shown()).toEqual(['Archive', 'Holidays', 'Marram']);
	});

	it('keeps the order by name when the facts cannot be read', async () => {
		serving({ 'GET /library/folders/facts': () => json({ detail: 'no' }, 500) });
		await open({ here: 'top-1', sort: 'largest' });

		expect(shown()).toEqual(['Archive', 'Holidays', 'Marram']);
	});

	it('orders by name backwards', async () => {
		serving();
		await open({ here: 'top-1', sort: 'name_za' });

		expect(shown()).toEqual(['Marram', 'Holidays', 'Archive']);
	});
});
