/* What a folder's menu opens and sends from the explorer, the count shown on the way past one, its
 * picture, and the ZIP files beside it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import FolderExplorer from './FolderExplorer.svelte';
import { libraryChanges } from './changes.svelte';
import { PRESS_HOLD_MS } from '$lib/components/common/tile-gesture.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { swapAsk } from '$lib/swap/ask.svelte';
import { REQUEST_WORDS } from '$lib/swap/requests';
import { swapMode } from '$lib/swap/mode.svelte';

interface Sent {
	method: string;
	path: string;
	query: URLSearchParams;
	body: unknown;
}

const folder = (id: string, parent: string | null, name: string) => ({
	id,
	root_id: 'r1',
	parent_id: parent,
	name,
	rel_path: parent ? name : ''
});
const FOLDERS = [
	folder('top-1', null, 'Videos'),
	folder('inner-1', 'top-1', 'Holidays'),
	folder('inner-2', 'top-1', 'marram')
];
const ZIP = { folder_id: 'top-1', name: 'beach.zip', photo_set_id: null };

let host: HTMLElement;
let mounted: ReturnType<typeof FolderExplorer> | null = null;
let sent: Sent[];
let answers: Record<string, () => Response>;

function json(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'content-type': 'application/json' }
	});
}

beforeEach(() => {
	sent = [];
	answers = {
		'GET /library/folders': () => json({ folders: FOLDERS }),
		'GET /photo-sets/zips': () => json({ zips: [ZIP] }),
		'GET /assets': () => json({ items: [], total: 0 })
	};
	host = document.body.appendChild(document.createElement('div'));
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
	vi.spyOn(toasts, 'show').mockReturnValue(0);
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: URL | RequestInfo, init?: RequestInit) => {
			const address = new URL(String(url), 'http://sift.test');
			const one = {
				method: (init?.method ?? 'GET').toUpperCase(),
				path: address.pathname.replace(/^\/api/, ''),
				query: address.searchParams,
				body: init?.body ? JSON.parse(String(init.body)) : undefined
			};
			sent.push(one);
			const answer = answers[`${one.method} ${one.path}`]?.();
			if (answer) return answer;
			if (one.path === '/sharing/groups/on') return json({ groups: [] });
			if (one.path === '/sharing/on')
				return json(one.body.things.map(() => ({ grants: [], groups: [] })));
			return json(one.path.startsWith('/sharing') ? [] : {});
		})
	);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
	swapMode.leave();
	swapAsk.open = false;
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
const tile = (id: string) => host.querySelector<HTMLElement>(`[data-tile-id="${id}"]`)!;
const ZIP_KEY = 'zip:beach.zip';

async function eventually(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

async function open(props: ComponentProps<typeof FolderExplorer> = {}, last = ZIP_KEY) {
	mounted = mount(FolderExplorer, { target: host, props: { here: 'top-1', ...props } });
	await eventually(() => expect(tile(last)).not.toBeNull());
	return mounted;
}

/** A row of the menu opened last: the ground under a tile has a menu of its own. */
const row = (label: string) =>
	[
		...([...document.querySelectorAll('[role="menu"]')]
			.at(-1)
			?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])
	].find((one) => words(one) === label);

/* The things the sheet last asked about. */
const sharedAbout = () =>
	(
		(asked('POST', '/sharing/on').at(-1)?.body as { things?: { object_id: string }[] } | undefined)
			?.things ?? []
	).map((one) => one.object_id);

async function openMenuOn(id: string, holding: string) {
	tile(id).dispatchEvent(
		new MouseEvent('contextmenu', { bubbles: true, clientX: 40, clientY: 40 })
	);
	await eventually(() => expect(row(holding), `no row reading ${holding}`).toBeDefined());
}

async function choose(id: string, label: string) {
	await openMenuOn(id, label);
	row(label)!.click();
	flushSync();
}

function pick(...ids: string[]) {
	for (const id of ids)
		tile(id).dispatchEvent(
			new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
		);
	flushSync();
}

const dialog = (holding: string) =>
	eventually(() =>
		expect([...document.querySelectorAll('[role="dialog"]')].map(words).join(' | ')).toContain(
			holding
		)
	);

describe("a folder's menu", () => {
	it('says what the folder is, from Properties', async () => {
		answers['GET /library/folders/inner-1/properties'] = () =>
			json({
				location: 'D:\\Videos\\Holidays',
				file_count: 12,
				folder_count: 2,
				size_bytes: 2048,
				created_at: null
			});
		await open();

		await choose('inner-1', 'Properties');

		await dialog('D:\\Videos\\Holidays');
		await dialog('12 Files, 2 Folders');
	});

	it('asks the stash-boxes about the files in it', async () => {
		await open();
		await choose('inner-1', 'Auto-enrich this folder');

		await eventually(() =>
			expect(asked('POST', '/stash-boxes/scan').map((one) => one.body)).toEqual([
				{ folder: 'inner-1', auto: true }
			])
		);
	});

	it('opens the sheet that moves it to another drive, about that folder', async () => {
		await open();
		await choose('inner-2', 'Move folder\u2026');

		await dialog('Move marram to another drive or NAS');
	});

	it('offers it in a swap, and takes it back out', async () => {
		await open();
		await choose('inner-1', 'Offer in a swap');
		expect(swapMode.picks).toEqual([{ kind: 'folder', id: 'inner-1', name: 'Holidays' }]);

		await choose('inner-1', 'Remove from the swap');
		expect(swapMode.picks).toEqual([]);
	});

	it('creates a Photo Set of it', async () => {
		answers['POST /photo-sets/from-folders'] = () =>
			json({
				created: [],
				left: [{ name: 'Holidays', why: 'already', zip: false }],
				receipt: null
			});
		await open();
		await choose('inner-1', 'Create a Photo Set');

		await eventually(() => expect(said()).toEqual(['Holidays is already a Photo Set']));
		expect(asked('POST', '/photo-sets/from-folders')[0].body).toEqual({
			folder_ids: ['inner-1'],
			zips: []
		});
	});

	it('opens sharing on it, and on every folder picked with it', async () => {
		await open();
		await choose('inner-1', 'Share');
		await dialog('Holidays');
		await eventually(() => expect(sharedAbout()).toEqual(['inner-1']));
		document
			.querySelector('[role="dialog"]')!
			.dispatchEvent(
				new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
			);
		await eventually(() => expect(document.querySelector('[role="dialog"]')).toBeNull());

		pick('inner-1', 'inner-2');
		await choose('inner-1', 'Share');
		await dialog('2 folders');
		await eventually(() => expect(sharedAbout()).toEqual(['inner-1', 'inner-2']));
	});

	it("aims Add to at the folder's own files, and says when it holds none", async () => {
		await open();
		await openMenuOn('inner-1', 'Add to');
		const door = row('Add to')!;
		door.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }));
		door.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, button: 0 }));
		door.click();
		await eventually(() => expect(row('Favorites')).toBeDefined());
		row('Favorites')!.click();

		await eventually(() => expect(said()).toEqual(['Holidays has no files to add']));
		expect(asked('GET', '/assets').map((one) => one.query.get('in'))).toEqual(['inner-1']);
	});

	it('lets a guest ask for it in a swap', async () => {
		session.viewer = { role: 'guest', can_save_to_device: true } as Viewer;
		await open({}, 'inner-2');
		await choose('inner-2', REQUEST_WORDS.act);

		expect(swapAsk.open).toBe(true);
		expect(swapAsk.title).toContain('marram');
	});
});

describe('the folder that is open', () => {
	it('says what it is when the screen asks', async () => {
		answers['GET /library/folders/top-1/properties'] = () =>
			json({
				location: 'D:\\Videos',
				file_count: 1,
				folder_count: 1,
				size_bytes: 10,
				created_at: null
			});
		const explorer = await open();

		explorer.showProperties();

		await dialog('1 File, 1 Folder');
	});

	it('says nothing at the top, where no folder is open', async () => {
		const explorer = await open({ here: null, whole: true }, 'top-1');

		explorer.showProperties();
		flushSync();

		expect(document.querySelector('[role="dialog"]')).toBeNull();
		expect(sent.some((one) => one.path.endsWith('/properties'))).toBe(false);
	});
});

describe('the count on the way past a folder', () => {
	async function hover(id: string) {
		tile(id).dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		await eventually(() => expect(document.querySelector('.tally')).not.toBeNull());
	}
	const tallies = () => [...document.querySelectorAll('.tally')].map(words);

	it('reads while it is asked, then says files, room and folders', async () => {
		let answer: (response: Response) => void = () => {};
		await open();
		vi.mocked(fetch).mockImplementationOnce(() => new Promise((settle) => (answer = settle)));
		await hover('inner-1');
		expect(tallies()).toEqual(['Reading\u2026']);

		answer(json({ file_count: 1954, folder_count: 3, size_bytes: 0 }));

		await eventually(() => expect(tallies()).toHaveLength(3));
		expect(tallies()[0]).toBe((1954).toLocaleString());
		expect(tallies()[2]).toBe('3');
	});

	it('tells a guest the files they may see, and never asks for the properties', async () => {
		session.viewer = { role: 'guest', can_save_to_device: true } as Viewer;
		answers['GET /library/folders/inner-1'] = () =>
			json({
				id: 'inner-1',
				root_id: 'r1',
				parent_id: 'top-1',
				name: 'Holidays',
				file_count: 1954
			});
		const explorer = await open({ sort: 'largest' }, 'inner-2');
		await hover('inner-1');
		await hover('inner-1');

		await eventually(() => expect(tallies()).toEqual([(1954).toLocaleString()]));
		expect(asked('GET', '/library/folders/inner-1')).toHaveLength(1);

		explorer.showProperties();
		await eventually(() => expect(document.querySelector('[role="dialog"]')).not.toBeNull());
		expect(sent.filter((one) => /\/(properties|facts)$/.test(one.path))).toEqual([]);
	});

	it('says it is not known when it cannot be read', async () => {
		answers['GET /library/folders/inner-1/properties'] = () => json({ detail: 'gone' }, 404);
		await open();
		await hover('inner-1');

		await eventually(() => expect(tallies()).toEqual(['Not known']));
	});
});

describe("a folder's picture", () => {
	const COVER = { id: 'asset-1', thumb: true, concealed: false, art: 'token-1' };
	const picture = () => tile('inner-1').querySelector('img');

	it('is its first file, and its glyph again when that will not load', async () => {
		answers['GET /assets'] = () => json({ items: [COVER], total: 1 });
		await open({ view: 'thumbs' });
		await eventually(() => expect(picture()?.getAttribute('src')).toContain('asset-1'));
		const glyph = words(tile('inner-1'));

		picture()!.dispatchEvent(new Event('error'));
		flushSync();

		expect(picture()).toBeNull();
		expect(tile('inner-1').querySelector('.art')?.childElementCount).toBe(1);
		expect(words(tile('inner-1'))).toBe(glyph);
	});

	it('is the glyph where its files cannot be read', async () => {
		answers['GET /assets'] = () => json({ detail: 'down' }, 500);
		await open({ view: 'thumbs' });
		await eventually(() => expect(asked('GET', '/assets')).toHaveLength(2));
		await eventually(() =>
			expect(tile('inner-1').querySelector('.art')?.childElementCount).toBe(1)
		);

		expect(picture()).toBeNull();
	});
});

describe('holding a tile', () => {
	it.each(
		['inner-1', ZIP_KEY].flatMap((id) =>
			['pointerup', 'pointerleave', 'pointercancel'].map((ending) => ({ id, ending }))
		)
	)('picks $id, unless $ending comes first', async ({ id, ending }) => {
		const onmove = vi.fn();
		await open({ onmove });
		vi.useFakeTimers();
		const picked = () => tile(id).getAttribute('aria-pressed') === 'true';
		const hold = () => {
			tile(id).dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		};

		hold();
		tile(id).dispatchEvent(new PointerEvent(ending, { bubbles: true }));
		vi.advanceTimersByTime(PRESS_HOLD_MS + 1);
		flushSync();
		expect(picked()).toBe(false);

		hold();
		vi.advanceTimersByTime(PRESS_HOLD_MS + 1);
		flushSync();
		expect(picked()).toBe(true);
		window.dispatchEvent(new PointerEvent('pointerup'));
		tile(id).click();
		expect(onmove).not.toHaveBeenCalled();
	});
});

describe('a press while a swap is being picked', () => {
	it('picks the folder for the swap rather than opening it', async () => {
		const onmove = vi.fn();
		await open({ onmove });
		swapMode.enter();
		flushSync();

		tile('inner-1').click();

		expect(swapMode.has('folder', 'inner-1')).toBe(true);
		expect(onmove).not.toHaveBeenCalled();
	});
});

describe('the ZIP files', () => {
	it('go when they can no longer be read, and the folders stay', async () => {
		await open();
		answers['GET /photo-sets/zips'] = () => json({ detail: 'gone' }, 404);

		libraryChanges.changed();

		await eventually(() => expect(tile(ZIP_KEY)).toBeNull());
		expect(tile('inner-1')).not.toBeNull();
	});

	it('are drawn as tiles among the pictures', async () => {
		await open({ view: 'thumbs' });

		expect(tile(ZIP_KEY).querySelector('.art')).not.toBeNull();
		expect(tile(ZIP_KEY).querySelector('.what')?.textContent).toBe('beach.zip');
	});
});

describe('naming a folder', () => {
	it('is let go with Escape, writing nothing', async () => {
		await open();
		await choose('inner-1', 'Rename');
		await dialog('Rename this folder');

		document
			.querySelector('[role="dialog"]')!
			.dispatchEvent(
				new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
			);

		await eventually(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
		expect(sent.some((one) => one.method === 'PATCH')).toBe(false);
	});
});
