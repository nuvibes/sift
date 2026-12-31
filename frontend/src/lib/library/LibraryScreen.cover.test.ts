/* Several library folders told one thing together, the sheets a folder's own menu opens, and the
 * folders a scan imports while a row stands open. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import LibraryScreen from './LibraryScreen.svelte';
import { arrivals } from './changes.svelte';
import { PRESS_HOLD_MS } from '$lib/components/common/tile-gesture.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { drilldown } from '$lib/settings-ui/drilldown.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

interface Sent {
	method: string;
	path: string;
	query: string;
	body: unknown;
}

function root(id: string, name: string, over: Record<string, unknown> = {}) {
	return {
		id,
		name,
		path: `D:\\Media\\${name}`,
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

function folder(id: string, rootId: string, parent: string | null, name: string) {
	return { id, root_id: rootId, parent_id: parent, name, rel_path: parent ? name : '' };
}

const VIDEOS = root('r1', 'Videos');
const CLIPS = root('r2', 'Clips');
const TOPS = [folder('top-1', 'r1', null, 'Videos'), folder('top-2', 'r2', null, 'Clips')];
const HOLIDAYS = folder('in-1', 'r1', 'top-1', 'Holidays');

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let sent: Sent[];
let roots: unknown[];
let folders: unknown[];
let answers: Record<string, (one: Sent) => Response>;

function json(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'content-type': 'application/json' }
	});
}

const EMPTY: Record<string, unknown> = {
	'/settings': { sections: [] },
	'/library/grants': { grants: [] },
	'/library/browse': { path: null, entries: [], parent: null },
	'/site-options': { items: [] },
	'/organize/rules': { rules: [] },
	'/library/roots/change-location/last': null,
	'/library/roots/change-location/plan': { folders: [] },
	'/importing/folders': { folders: [], keys: [], labels: {} }
};

beforeEach(() => {
	sent = [];
	roots = [VIDEOS, CLIPS];
	folders = [...TOPS, HOLIDAYS];
	answers = {};
	host = document.body.appendChild(document.createElement('div'));
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
	vi.spyOn(toasts, 'show').mockReturnValue(0);
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: URL | RequestInfo, init?: RequestInit) => {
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
			if (path === '/sharing/groups/on') return json({ groups: [] });
			if (path === '/sharing/on')
				return json(one.body.things.map(() => ({ grants: [], groups: [] })));
			if (path.startsWith('/sharing')) return json([]);
			return json(path in EMPTY ? EMPTY[path] : {});
		})
	);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
	drilldown.close();
	vi.useRealTimers();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

const words = (at: Element | null | undefined) =>
	(at?.textContent ?? '')
		.replace(/[\uE000-\uF8FF]/g, '')
		.replace(/\s+/g, ' ')
		.trim();
const said = () => vi.mocked(toasts.show).mock.calls.map(([one]) => wordsOf(one));
const asked = (method: string, path: string) =>
	sent.filter((one) => one.method === method && one.path === path);
/* The things the sheet last asked about. */
const sharedAbout = () =>
	(
		(asked('POST', '/sharing/on').at(-1)?.body as { things?: { object_id: string }[] } | undefined)
			?.things ?? []
	).map((one) => one.object_id);
const subject = (id: string) => host.querySelector<HTMLElement>(`[data-tile-id="${id}"]`)!;
const buttonReading = (label: string, within: ParentNode = document) =>
	[...within.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === label
	);

async function open() {
	mounted = mount(LibraryScreen, { target: host });
	await vi.waitFor(() => {
		flushSync();
		expect(subject('top-1')).not.toBeNull();
	});
}

function pick(...ids: string[]) {
	for (const id of ids) {
		subject(id).dispatchEvent(
			new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
		);
		flushSync();
	}
}

const row = (label: string) =>
	[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(one) => words(one) === label
	);

/** Open the menu behind a button, up to the point one of its rows is drawn. */
async function openMenu(door: string, holding: string) {
	const button = buttonReading(door);
	expect(button, `no button reading ${door}`).toBeDefined();
	button!.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	await vi.waitFor(() => expect(row(holding), `no row reading ${holding}`).toBeDefined());
}

async function choose(door: string, label: string) {
	await openMenu(door, label);
	row(label)!.click();
	flushSync();
}

const dialog = async (holding: string) => {
	let found: Element | undefined;
	await vi.waitFor(() => {
		flushSync();
		found = [...document.querySelectorAll('[role="dialog"], [role="alertdialog"]')].find((one) =>
			words(one).includes(holding)
		);
		expect(found, `no dialog saying ${holding}`).toBeDefined();
	});
	return found!;
};

describe('two library folders picked together', () => {
	it('are asked about at once, and named in one sentence', async () => {
		await open();
		pick('top-1', 'top-2');

		await choose('More for 2 folders', 'Auto-enrich');

		await vi.waitFor(() =>
			expect(said()).toEqual(['Asking the stash-boxes about the files in Videos and Clips'])
		);
		expect(asked('POST', '/stash-boxes/scan').map((one) => one.body)).toEqual([
			{ folder: 'top-1', auto: true },
			{ folder: 'top-2', auto: true }
		]);
	});

	it('are each scanned whole, by their library folder', async () => {
		await open();
		pick('top-1', 'top-2');

		await choose('More for 2 folders', 'Scan now');

		await vi.waitFor(() => expect(said()).toEqual(['Checking Videos and Clips for new files']));
		for (const id of ['r1', 'r2']) {
			const [scan] = asked('POST', `/library/roots/${id}/rescan`);
			expect(scan.query).toBe('?scan_only=true');
		}
	});

	it('are kept local, and the marks are read again', async () => {
		await open();
		pick('top-1', 'top-2');
		const reads = asked('GET', '/library/folders').length;

		await choose('More for 2 folders', "Don't enrich");

		await vi.waitFor(() => expect(asked('GET', '/library/folders').length).toBeGreaterThan(reads));
		for (const id of ['top-1', 'top-2']) {
			expect(asked('PUT', `/stash-boxes/enrichment/folder/${id}/keep-local`)[0].body).toEqual({
				kept_local: true
			});
		}
	});

	it('are kept out of swaps, and the marks are read again', async () => {
		await open();
		pick('top-1', 'top-2');
		const reads = asked('GET', '/library/folders').length;

		await choose('More for 2 folders', "Don't swap");

		await vi.waitFor(() => expect(asked('GET', '/library/folders').length).toBeGreaterThan(reads));
		expect(said()).toEqual(["Sift won't offer Videos and Clips in a swap, or any file inside"]);
	});

	it('are hidden from the bar, and the pick is let go', async () => {
		await open();
		pick('top-1', 'top-2');
		const reads = asked('GET', '/library/folders').length;

		buttonReading('Hide')!.click();

		await vi.waitFor(() => expect(asked('GET', '/library/folders').length).toBeGreaterThan(reads));
		flushSync();
		for (const id of ['top-1', 'top-2'])
			expect(asked('PUT', `/folders/${id}/vault`)[0].body).toEqual({ vault: true });
		expect(said()).toEqual(['Hid 2 folders. Unlock Hidden to see what you hid.']);
		expect(host.querySelector('section.picking')).toBeNull();
	});

	it('leaves the library as read when neither could be hidden', async () => {
		answers['PUT /folders/top-1/vault'] = () => json({ detail: 'No.' }, 500);
		answers['PUT /folders/top-2/vault'] = () => json({ detail: 'No.' }, 500);
		await open();
		pick('top-1', 'top-2');
		const reads = asked('GET', '/library/folders').length;

		buttonReading('Hide')!.click();

		await vi.waitFor(() => expect(said()).toEqual(["Sift couldn't hide what you chose"]));
		expect(asked('GET', '/library/folders')).toHaveLength(reads);
	});

	it('open one sharing sheet about both', async () => {
		await open();
		pick('top-1', 'top-2');

		buttonReading('Share')!.click();

		await dialog('2 folders');
		await vi.waitFor(() => expect(sharedAbout()).toEqual(['top-1', 'top-2']));
	});

	it('change location together, from the folder that holds them both', async () => {
		await open();
		pick('top-1', 'top-2');

		await choose('More for 2 folders', 'Change location');

		const sheet = await dialog('Old location');
		expect(words(sheet)).toContain('D:\\Media');
		expect(words(sheet)).not.toContain('D:\\Media\\Videos');
	});

	it('are not offered Change location from two different places', async () => {
		roots = [VIDEOS, root('r2', 'Clips', { path: 'E:\\Clips' })];
		await open();
		pick('top-1', 'top-2');

		await openMenu('More for 2 folders', 'Scan now');

		expect(row('Change location')).toBeUndefined();
	});

	it('are let go of by Escape', async () => {
		await open();
		pick('top-1', 'top-2');
		expect(host.querySelector('section.picking')).not.toBeNull();

		const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
		document.body.dispatchEvent(escape);
		flushSync();

		expect(host.querySelector('section.picking')).toBeNull();
		expect(escape.defaultPrevented).toBe(true);
	});
});

it('lists every library folder, however many there are, with no press for the rest', async () => {
	roots = Array.from({ length: 23 }, (_, at) => root(`r${at + 1}`, `Folder ${at + 1}`));
	mounted = mount(LibraryScreen, { target: host });
	const list = () => host.querySelector('[aria-label="Library folders"]');
	await vi.waitFor(() => {
		flushSync();
		expect(list()).not.toBeNull();
	});
	expect([...list()!.querySelectorAll('.name-words')].map(words)).toEqual(
		Array.from({ length: 23 }, (_, at) => `Folder ${at + 1}`)
	);
	const inSection = [...list()!.closest('section')!.querySelectorAll('button')].map(words);
	expect(inSection.filter((label) => /^Show \d+ more$/.test(label))).toEqual([]);
});

describe('a press on a library folder', () => {
	it('opens it out, and picks nothing', async () => {
		await open();

		subject('top-1').click();
		flushSync();

		expect(host.querySelector('[aria-label="Folders in Videos"]')).not.toBeNull();
		expect(host.querySelector('section.picking')).toBeNull();
	});

	it.each(['pointerup', 'pointerleave', 'pointercancel'])(
		'picks it when held, unless %s comes first',
		async (ending) => {
			await open();
			vi.useFakeTimers();
			const hold = () =>
				subject('top-1').dispatchEvent(
					new PointerEvent('pointerdown', { bubbles: true, button: 0 })
				);

			hold();
			subject('top-1').dispatchEvent(new PointerEvent(ending, { bubbles: true }));
			vi.advanceTimersByTime(PRESS_HOLD_MS + 1);
			flushSync();
			expect(host.querySelector('section.picking')).toBeNull();

			hold();
			vi.advanceTimersByTime(PRESS_HOLD_MS + 1);
			flushSync();
			expect(host.querySelector('section.picking')).not.toBeNull();
			window.dispatchEvent(new PointerEvent('pointerup'));
		}
	);
});

describe("one library folder's menu", () => {
	it('asks the stash-boxes about the files in it', async () => {
		await open();
		await choose('More for Videos', 'Auto-enrich this folder');

		await vi.waitFor(() =>
			expect(asked('POST', '/stash-boxes/scan')[0]?.body).toEqual({ folder: 'top-1', auto: true })
		);
	});

	it('opens sharing on it', async () => {
		await open();
		await choose('More for Clips', 'Edit sharing');

		await dialog('Clips');
		await vi.waitFor(() => expect(sharedAbout()).toEqual(['top-2']));
	});

	it("opens the folder's own import settings", async () => {
		answers['GET /importing/folders'] = () =>
			json({
				folders: [{ root_id: 'r2', name: 'Clips', answers: {} }],
				keys: ['importing.example'],
				labels: { 'importing.example': 'Make previews' }
			});
		await open();
		await choose('More for Clips', 'Edit import settings');

		await vi.waitFor(() => expect(drilldown.title).toBe('Clips'));
	});

	it('opens sharing from the mark a shared folder wears', async () => {
		roots = [root('r1', 'Videos', { shared: true, shared_here: true }), CLIPS];
		await open();

		const mark = [...host.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
			one.getAttribute('aria-label')?.endsWith('Open sharing')
		);
		expect(mark, 'no sharing mark').toBeDefined();
		mark!.click();
		flushSync();

		await dialog('Videos');
		await vi.waitFor(() => expect(sharedAbout()).toEqual(['top-1']));
	});
});

describe('a folder inside one, from its own menu', () => {
	it.each([
		['Share', () => dialog('Holidays')],
		[
			'Hide',
			() =>
				vi.waitFor(() =>
					expect(asked('PUT', '/folders/in-1/vault')[0]?.body).toEqual({ vault: true })
				)
		],
		[
			'Auto-enrich this folder',
			() =>
				vi.waitFor(() =>
					expect(asked('POST', '/stash-boxes/scan')[0]?.body).toEqual({
						folder: 'in-1',
						auto: true
					})
				)
		]
	])('answers %s about that folder', async (row, happened) => {
		await open();
		subject('top-1').click();
		flushSync();

		await choose('Actions for Holidays', row);
		await happened();
	});
});

describe('a scan under way', () => {
	it('brings new folders in under an open row, and leaves a shut one alone', async () => {
		roots = [root('r1', 'Videos', { scanning: true }), CLIPS];
		folders = TOPS;
		await open();
		const reads = asked('GET', '/library/folders').length;
		arrivals.changed();
		flushSync();
		expect(asked('GET', '/library/folders')).toHaveLength(reads);
		void unmount(mounted!);
		await open();
		subject('top-1').click();
		flushSync();
		expect(words(host)).toContain('Sift is still scanning this folder.');

		folders = [...TOPS, HOLIDAYS];
		arrivals.changed();

		await vi.waitFor(() => {
			flushSync();
			expect(words(host.querySelector('[aria-label="Folders in Videos"]'))).toContain('Holidays');
		});
	});
});

describe('a changed location', () => {
	it("is read into the list once the folder's files are checked at their new place", async () => {
		const BASE = '/library/roots/change-location';
		answers[`GET ${BASE}/last`] = () =>
			json({ root_ids: ['r1'], from_start: 'E:\\Old', to_start: 'D:\\Media' });
		answers[`POST ${BASE}/plan`] = () =>
			json({
				folders: [
					{ root_id: 'r1', name: 'Videos', path: 'D:\\Media\\Videos', new_path: 'E:\\Old\\Videos' }
				]
			});
		answers[`POST ${BASE}/check`] = () =>
			json({
				id: 'c1',
				state: 'done',
				folders: [{ root_id: 'r1', state: 'done', verdict: 'good', said: 'All there' }]
			});
		answers[`POST ${BASE}`] = () => {
			roots = [root('r1', 'Videos', { path: 'E:\\Old\\Videos' }), CLIPS];
			return json({ moved: [{ id: 'r1', name: 'Videos' }], notes: [] });
		};
		await open();
		await choose('More for Videos', 'Change location');
		const sheet = await dialog('Old location');
		const press = async (label: string) => {
			await vi.waitFor(() => {
				flushSync();
				expect(buttonReading(label, sheet)?.disabled, label).toBe(false);
			});
			pressWithMouse(buttonReading(label, sheet));
		};

		await press('Undo');
		await press('Check the new location');
		await press('Change location');

		await vi.waitFor(() => {
			flushSync();
			expect(words(host)).toContain('E:\\Old\\Videos');
		});
	});
});
