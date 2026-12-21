/* ZIP files of pictures, drawn after a folder's folders for an admin: one row in their menu, and
 * picked beside folders as one press. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import FolderExplorer from './FolderExplorer.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const FOLDERS = {
	folders: [
		{ id: 'top-1', root_id: 'r1', parent_id: null, name: 'Videos', rel_path: '' },
		{ id: 'inner-1', root_id: 'r1', parent_id: 'top-1', name: 'Holidays', rel_path: 'Holidays' }
	]
};

const ZIPS = {
	zips: [
		{ folder_id: 'top-1', name: 'beach.zip', photo_set_id: null },
		{ folder_id: 'top-1', name: 'pier.zip', photo_set_id: 'set-1' }
	]
};

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'content-type': 'application/json' }
	});
}

const pressed: unknown[] = [];

function serving() {
	const mock = vi.fn(async (url: URL | RequestInfo, init?: RequestInit): Promise<Response> => {
		const path = new URL(String(url), 'http://sift.test').pathname;
		if (path.endsWith('/library/folders')) return json(FOLDERS);
		if (path.endsWith('/photo-sets/zips')) return json(ZIPS);
		if (path.endsWith('/photo-sets/from-folders')) {
			pressed.push(JSON.parse(String(init?.body)));
			return json({ created: [], left: [], receipt: null });
		}
		if (path.endsWith('/assets')) return json({ items: [], total: 0 });
		return json({});
	});
	globalThis.fetch = mock as unknown as typeof fetch;
	return mock;
}

async function settle(times = 4) {
	for (let round = 0; round < times; round += 1) {
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}
}

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

function words(row: Element): string {
	return (row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
}

function menuRows(): string[] {
	const menu = [...document.querySelectorAll('[role="menu"]')].at(-1);
	return [...(menu?.querySelectorAll('[role="menuitem"]') ?? [])].map(words);
}

function tile(name: string): HTMLElement {
	return [...host.querySelectorAll<HTMLElement>('[data-tile-id]')].find((one) =>
		one.textContent?.includes(name)
	)!;
}

function openMenuOn(name: string) {
	tile(name).dispatchEvent(
		new MouseEvent('contextmenu', { bubbles: true, clientX: 40, clientY: 40 })
	);
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	pressed.length = 0;
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	session.viewer = undefined;
	document.body.innerHTML = '';
	globalThis.fetch = originalFetch;
});

describe('ZIP files among the folders', () => {
	it('draws them after the folders, by name, with the ZIP glyph', async () => {
		serving();
		mounted = mount(FolderExplorer, { target: host, props: { here: 'top-1' } });
		await settle();

		const names = [...host.querySelectorAll('.what')].map((one) => one.textContent?.trim());
		expect(names).toEqual(['Holidays', 'beach.zip', 'pier.zip']);
		expect(tile('beach.zip').getAttribute('data-tile-id')).toBe('zip:beach.zip');
	});

	it('asks for none at the top of the tree, nor for a guest', async () => {
		const asked = serving();
		mounted = mount(FolderExplorer, { target: host, props: { here: null } });
		await settle();
		void unmount(mounted);
		session.viewer = { role: 'guest', can_save_to_device: true } as Viewer;
		mounted = mount(FolderExplorer, { target: host, props: { here: 'top-1' } });
		await settle();

		const paths = asked.mock.calls.map(
			([url]) => new URL(String(url), 'http://sift.test').pathname
		);
		expect(paths.some((path) => path.endsWith('/photo-sets/zips'))).toBe(false);
	});

	it('offers Create a Photo Set alone, and presses it for that ZIP file', async () => {
		serving();
		mounted = mount(FolderExplorer, { target: host, props: { here: 'top-1' } });
		await settle();

		openMenuOn('beach.zip');
		await vi.waitFor(() => expect(menuRows()).toEqual(['Create a Photo Set']), { timeout: 5000 });
		const row = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].at(-1)!;
		row.click();
		await vi.waitFor(() => expect(pressed).toHaveLength(1));

		expect(pressed[0]).toEqual({
			folder_ids: [],
			zips: [{ folder_id: 'top-1', name: 'beach.zip' }]
		});
	});

	it('picked beside a folder, offers only what both share, as one press', async () => {
		serving();
		mounted = mount(FolderExplorer, { target: host, props: { here: 'top-1' } });
		await settle();

		for (const name of ['Holidays', 'beach.zip']) {
			tile(name).dispatchEvent(
				new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
			);
			flushSync();
		}
		openMenuOn('Holidays');
		await vi.waitFor(() => expect(menuRows()).toEqual(['Create a Photo Set']), { timeout: 5000 });
		[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].at(-1)!.click();
		await vi.waitFor(() => expect(pressed).toHaveLength(1));

		expect(pressed[0]).toEqual({
			folder_ids: ['inner-1'],
			zips: [{ folder_id: 'top-1', name: 'beach.zip' }]
		});
	});
});
