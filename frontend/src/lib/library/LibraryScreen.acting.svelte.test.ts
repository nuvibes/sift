/* The library folders on the Library pane: what each row says about where its folder is, opening
 * one out, its menu's Scan now and Remove, picking one, the empty and failed screens, and the
 * preferences registered into the section. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import LibraryScreen from './LibraryScreen.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function root(over: Record<string, unknown> = {}) {
	return {
		id: 'r1',
		name: 'Videos',
		path: 'D:\\Videos',
		kind: 'local',
		machine: null,
		presence: null,
		reachable: true,
		scanning: false,
		shared: false,
		shared_here: false,
		restricted: false,
		restricted_here: false,
		vault: false,
		created_at: 0,
		...over
	};
}

const TOP = { id: 'top-1', root_id: 'r1', parent_id: null, name: 'Videos', rel_path: '' };
const INNER = {
	id: 'in-1',
	root_id: 'r1',
	parent_id: 'top-1',
	name: 'Holidays',
	rel_path: 'Holidays'
};

interface Sent {
	method: string;
	path: string;
	query: string;
	body: unknown;
}

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'content-type': 'application/json' }
	});
}

/** The server: the roots and folders a test names, and whatever it answers on top. */
function serving(
	roots: unknown[],
	folders: unknown[] = [TOP, INNER],
	answers: Record<string, (sent: Sent) => Response | Promise<Response>> = {},
	settings: unknown[] = []
) {
	const sent: Sent[] = [];
	globalThis.fetch = vi.fn(async (url: URL | RequestInfo, init?: RequestInit) => {
		const address = new URL(String(url), 'http://sift.test');
		const path = address.pathname.replace(/^\/api/, '');
		const one = {
			method: (init?.method ?? 'GET').toUpperCase(),
			path,
			query: address.search,
			body: init?.body ? JSON.parse(String(init.body)) : undefined
		};
		sent.push(one);
		const answer = answers[`${one.method} ${path}`];
		if (answer) return answer(one);
		if (path === '/library/folders') return json({ folders });
		if (path === '/library/roots') return json({ roots });
		if (path === '/settings') return json({ sections: [{ name: 'Library', settings }] });
		if (path === '/library/grants') return json({ grants: [] });
		if (path === '/library/browse') return json({ path: null, entries: [], parent: null });
		if (path === '/site-options') return json({ items: [] });
		if (path === '/organize/rules') return json({ rules: [] });
		if (path === '/library/roots/change-location/last') return json(null);
		if (path === '/library/roots/change-location/plan') return json({ folders: [] });
		if (path === '/importing/folders') return json({ folders: [], keys: [], labels: {} });
		return json({});
	}) as unknown as typeof fetch;
	return sent;
}

async function settle(times = 8) {
	for (let round = 0; round < times; round += 1) {
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}
}

async function open() {
	mounted = mount(LibraryScreen, { target: host });
	await settle();
}

const words = (row: Element | null | undefined) =>
	(row?.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const menuRows = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
const badge = () => host.querySelector('.marks [role="img"]')?.getAttribute('aria-label');

async function inMenuOf(name: string, row: string) {
	const door = host.querySelector<HTMLButtonElement>(`button[aria-label="More for ${name}"]`);
	expect(door, `no menu for ${name}`).not.toBeNull();
	door?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	await vi.waitFor(() => expect(menuRows().map(words)).toContain(row), { timeout: 5000 });
	menuRows()
		.find((one) => words(one) === row)
		?.click();
	await settle();
}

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

it('keeps the folder chosen in Add a folder where the library folders are read late', async () => {
	const incoming = { name: 'Incoming', path: 'C:\\Incoming' };
	let read = () => {};
	const late = new Promise<void>((done) => (read = done));
	serving([root()], [TOP], {
		'GET /library/roots': async () => {
			await late;
			return json({ roots: [root()] });
		},
		'GET /library/browse': ({ query }) => {
			const inside = new URLSearchParams(query).has('path');
			return json({
				path: inside ? incoming.path : '',
				entries: inside ? [] : [incoming],
				breadcrumb: inside ? [incoming] : []
			});
		}
	});
	await open();
	const named = (name: string) =>
		[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === name);
	const next = () => document.querySelector<HTMLButtonElement>('form.add button[type="submit"]')!;
	named('Add a folder')!.click();
	await vi.waitFor(() => expect(document.querySelector('form.add .entry')).not.toBeNull());
	document.querySelector<HTMLElement>('form.add .entry')!.click();
	await vi.waitFor(() => expect(document.querySelector('form.add [aria-current]')).not.toBeNull());
	expect(next().disabled, 'the rule step waits on the folders').toBe(true);

	read();
	await settle();

	expect(words(document.querySelector('form.add [aria-current]'))).toBe('Incoming');
	expect(next().disabled).toBe(false);
	next().click();
	await settle();
	expect(document.querySelector('.rule-step')).not.toBeNull();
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

describe('where each library folder is', () => {
	it('names the computer a local folder is on, where it knows it', async () => {
		serving([root({ machine: 'Study PC' })]);
		await open();

		expect(host.textContent).toContain('Videos');
		expect(badge()).toBe('On Study PC');
	});

	it('says a local folder is on a disk in the computer running Sift otherwise', async () => {
		serving([root()]);
		await open();

		expect(badge()).toBe('On a disk in the computer running Sift');
	});

	it('says why Sift may not write in a folder, beside where the folder is', async () => {
		const why = "Sift isn't allowed to write in this folder.";
		const badges = () =>
			[...host!.querySelectorAll('.badge')].map((one) => one.getAttribute('aria-label'));
		serving([root({ cannot_write: why })]);
		await open();
		expect(badges()).toEqual([why, 'On a disk in the computer running Sift']);
		void unmount(mounted!);

		serving([root({ cannot_write: null })]);
		await open();
		expect(badges()).toEqual(['On a disk in the computer running Sift']);
	});

	it('says when Sift cannot see a local folder', async () => {
		serving([root({ reachable: false })]);
		await open();

		expect(badge()).toBe("Sift can't find this folder. Check that its drive is connected.");
	});

	it('says a network folder is on a network drive, and when its drive is not answering', async () => {
		serving([root({ kind: 'nas' })]);
		await open();
		expect(badge()).toBe('On a network drive');
		void unmount(mounted!);

		serving([root({ kind: 'nas', reachable: null })]);
		await open();
		expect(badge()).toBe('On a network drive. Sift is checking the connection.');
		// The colour of an answer waits for the answer.
		expect(host!.querySelector('.badge[aria-label]')?.classList.contains('local')).toBe(true);
		void unmount(mounted!);

		serving([root({ kind: 'nas', reachable: false, presence: 'silent' })]);
		await open();
		expect(badge()).toContain("Sift can't connect to this drive.");
	});

	it('says when the folder is gone from a drive that answers', async () => {
		serving([root({ kind: 'nas', reachable: false, presence: 'missing' })]);
		await open();

		expect(badge()).toBe(
			"The drive is connected, but the folder isn't on it anymore. If you moved the folder, use Change location."
		);
	});
});

describe('opening a library folder out', () => {
	it('draws the folders inside it under its row, and shuts them again', async () => {
		serving([root()]);
		await open();
		expect(host.textContent).not.toContain('Holidays');

		host.querySelector<HTMLButtonElement>('button[aria-label*="what is inside Videos"]')?.click();
		await settle();
		expect(host.querySelector('[aria-label="Folders in Videos"]')?.textContent).toContain(
			'Holidays'
		);

		host.querySelector<HTMLButtonElement>('button[aria-label*="what is inside Videos"]')?.click();
		await settle();
		expect(host.textContent).not.toContain('Holidays');
	});

	it('says there are no folders inside one with none', async () => {
		serving([root()], [TOP]);
		await open();

		host.querySelector<HTMLButtonElement>('button[aria-label*="what is inside Videos"]')?.click();
		await settle();

		expect(host.textContent).toContain("This folder doesn't have any subfolders.");
	});

	it('says a folder still being scanned has its folders still to come', async () => {
		serving([root({ scanning: true })], [TOP]);
		await open();

		host.querySelector<HTMLButtonElement>('button[aria-label*="what is inside Videos"]')?.click();
		await settle();

		expect(host.textContent).toContain('Sift is still scanning this folder.');
	});
});

describe("a library folder's menu", () => {
	it('scans the folder and stops, from Scan now', async () => {
		const sent = serving([root()]);
		await open();

		await inMenuOf('Videos', 'Scan now');

		const scan = sent.find(
			(one) => one.method === 'POST' && one.path === '/library/roots/r1/rescan'
		);
		expect(scan, 'no scan was asked for').toBeDefined();
	});

	it('asks before removing the folder from Sift, then removes it', async () => {
		const sent = serving([root()]);
		await open();

		await inMenuOf('Videos', 'Remove');
		const title = document.querySelector('[role="alertdialog"] .title')?.textContent?.trim();
		expect(title).toBe('Remove Videos from Sift?');
		expect(sent.some((one) => one.method === 'DELETE')).toBe(false);
		[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
			.find((one) => words(one) === 'Remove')
			?.click();
		await settle();

		expect(sent.some((one) => one.method === 'DELETE' && one.path === '/library/roots/r1')).toBe(
			true
		);
	});
});

describe('a folder inside one, from its own menu', () => {
	it('scans that folder alone and says so', async () => {
		const sent = serving([root()]);
		await open();
		host.querySelector<HTMLButtonElement>('button[aria-label*="what is inside Videos"]')?.click();
		await settle();

		const door = host.querySelector<HTMLButtonElement>('button[aria-label="Actions for Holidays"]');
		expect(door, 'no menu on the inner folder').not.toBeNull();
		door?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		flushSync();
		await vi.waitFor(() => expect(menuRows().map(words)).toContain('Scan this folder'), {
			timeout: 5000
		});
		menuRows()
			.find((one) => words(one) === 'Scan this folder')
			?.click();
		await settle();

		const scan = sent.find((one) => one.path === '/library/roots/r1/rescan');
		expect(scan?.query).toContain('folder_id=in-1');
	});
});

describe('hiding a library folder', () => {
	it("puts its top folder in the vault from the row's menu", async () => {
		const sent = serving([root()]);
		await open();

		await inMenuOf('Videos', 'Hide');
		for (const press of [
			...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')
		]) {
			if (words(press) === 'Hide') press.click();
		}
		await settle();

		const put = sent.find((one) => one.method === 'PUT' && one.path === '/folders/top-1/vault');
		expect(put?.body).toEqual({ vault: true });
	});
});

describe('changing where a library folder is', () => {
	it("opens the sheet on that folder's own place", async () => {
		serving([root()]);
		await open();

		await inMenuOf('Videos', 'Change location');

		const sheet = document.querySelector('[role="dialog"], [role="alertdialog"]');
		expect(sheet?.textContent).toContain('Videos');
	});
});

describe('picking a library folder', () => {
	it('raises the bar over it with Ctrl held, and opens nothing out', async () => {
		serving([root()]);
		await open();

		const subject = host.querySelector<HTMLElement>('[data-tile-id="top-1"]')!;
		subject.dispatchEvent(
			new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
		);
		await settle();

		expect(host.querySelector('[aria-label="Folders in Videos"]')).toBeNull();
		expect(document.body.textContent).toContain('1 folder');
	});
});

describe('the screen as a whole', () => {
	it('says there are no folders yet on a library with none', async () => {
		serving([], []);
		await open();

		const empty = host.querySelector('.empty');
		expect(empty?.textContent).toContain('No folders yet');
		expect(empty?.textContent).toContain('Add a folder to import its photos and videos.');
		expect(empty?.querySelectorAll('button')).toHaveLength(1);
		expect(host.textContent).not.toContain('Move finished files to another storage location');
	});

	it("says the server's reason when the folders cannot be read", async () => {
		serving([], [], {
			'GET /library/folders': () =>
				new Response(JSON.stringify({ detail: 'The tree is broken.' }), {
					status: 500,
					headers: { 'content-type': 'application/json', 'Sift-Said': 'words' }
				})
		});
		await open();

		expect(
			host.querySelector('[role="alert"], .problem')?.textContent ?? host.textContent
		).toContain('The tree is broken.');
	});

	it('saves a preference registered into the section, and puts it back when refused', async () => {
		const sent = serving(
			[root()],
			[TOP],
			{
				'PUT /settings': () => json({ detail: 'No.' }, 400)
			},
			[{ key: 'library.example', label: 'Watch for new files', value: true, default: true }]
		);
		await open();
		const toggle = () => host.querySelector<HTMLButtonElement>('[id="library.example-control"]')!;
		expect(toggle().getAttribute('aria-checked')).toBe('true');

		toggle().click();
		await settle();

		expect(sent.some((one) => one.method === 'PUT' && one.path === '/settings')).toBe(true);
		expect(vi.mocked(toasts.show)).toHaveBeenCalledWith("Sift couldn't save the setting", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(toggle().getAttribute('aria-checked')).toBe('true');
	});
});
