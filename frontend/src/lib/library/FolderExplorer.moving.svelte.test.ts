/* Moving a folder elsewhere in its library, a ZIP file that is a Photo Set, the rows of a folder's
 * menu that hand over to another sheet or to the library, and the top of an empty tree. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { goto } from '$app/navigation';
import FolderExplorer from './FolderExplorer.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn(), pushState: vi.fn() }));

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

let ZIPS: unknown[] = [];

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
		if (path.endsWith('/photo-sets/zips')) return json({ zips: ZIPS });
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
	ZIPS = [];
	vi.mocked(goto).mockClear();
	globalThis.fetch = originalFetch;
	vi.restoreAllMocks();
});

describe('moving a folder', () => {
	it('offers everywhere in its library but itself, and moves it where chosen', async () => {
		const sent = serving();
		await open();

		await pressInMenuOf('Holidays', 'Move to\u2026');
		const choices = [
			...document.querySelectorAll('[role="dialog"] li button, [role="alertdialog"] li button')
		].map(words);
		expect(choices.some((one) => one.includes('Archive'))).toBe(true);
		expect(choices.some((one) => one.includes('Holidays'))).toBe(false);
		[
			...document.querySelectorAll<HTMLButtonElement>(
				'[role="dialog"] li button, [role="alertdialog"] li button'
			)
		]
			.find((one) => words(one).includes('Archive'))
			?.click();
		await settle(1);
		dialogButton('Move folder').click();
		await settle();

		expect(sent).toContainEqual({
			method: 'PATCH',
			path: '/library/folders/inner-1',
			body: { parent_id: 'inner-2' }
		});
	});

	it("says the server's refusal when the move is refused", async () => {
		serving({
			'PATCH /library/folders/inner-1': () =>
				new Response(JSON.stringify({ detail: 'That folder is busy.' }), {
					status: 409,
					headers: { 'content-type': 'application/json', 'Sift-Said': 'words' }
				})
		});
		await open();

		await pressInMenuOf('Holidays', 'Move to\u2026');
		[
			...document.querySelectorAll<HTMLButtonElement>(
				'[role="dialog"] li button, [role="alertdialog"] li button'
			)
		]
			.find((one) => words(one).includes('Archive'))
			?.click();
		await settle(1);
		dialogButton('Move folder').click();
		await settle();

		expect(said().join(' ')).toContain('That folder is busy.');
	});
});

describe('a ZIP file that is a Photo Set', () => {
	it('opens the Photo Set it became', async () => {
		ZIPS = [{ folder_id: 'top-1', name: 'pier.zip', photo_set_id: 'set-1' }];
		serving();
		await open();

		const zip = [...host.querySelectorAll<HTMLElement>('[data-tile-id]')].find((one) =>
			one.textContent?.includes('pier.zip')
		);
		expect(zip, 'no ZIP row').toBeDefined();
		zip?.click();
		await settle(1);

		expect(vi.mocked(goto)).toHaveBeenCalledWith('/photo-sets/set-1');
	});

	it('opens nothing for a ZIP file that is not one yet', async () => {
		ZIPS = [{ folder_id: 'top-1', name: 'beach.zip', photo_set_id: null }];
		serving();
		await open();

		[...host.querySelectorAll<HTMLElement>('[data-tile-id]')]
			.find((one) => one.textContent?.includes('beach.zip'))
			?.click();
		await settle(1);

		expect(vi.mocked(goto)).not.toHaveBeenCalled();
	});
});

describe("a folder's menu", () => {
	it('scans that folder alone', async () => {
		const sent = serving();
		await open();

		await pressInMenuOf('Holidays', 'Scan this folder');

		expect(
			sent.some((one) => one.method === 'POST' && one.path === '/library/roots/r1/rescan')
		).toBe(true);
	});

	it('opens the sheet that renames the files inside it', async () => {
		serving();
		await open();

		await pressInMenuOf('Holidays', 'Rename files in this folder');

		expect(document.querySelector('[role="dialog"], [role="alertdialog"]')).not.toBeNull();
	});
});

describe('the top of the tree', () => {
	it('says there are no folders yet where the library has none', async () => {
		serving({ 'GET /library/folders': () => json({ folders: [] }) });
		await open({ here: null });

		expect(host.textContent).toContain(
			'No folders yet. Add a folder in Settings > Folders and its files appear here.'
		);
	});

	it('sends no guest to a setting that is not theirs', async () => {
		session.viewer = { role: 'guest', can_save_to_device: true } as Viewer;
		serving({ 'GET /library/folders': () => json({ folders: [] }) });
		await open({ here: null });

		expect(words(host)).toContain('No folders have been shared with you yet.');
		expect(words(host)).not.toContain('Settings');
	});
});
