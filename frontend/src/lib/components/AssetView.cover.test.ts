/*
 * One open file: what its menus do to it, the keys and the phone that act on it, and where a loop
 * or a face starts it playing.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

const served = vi.hoisted(() => ({
	file: {} as Record<string, unknown>,
	organize: {} as Record<string, unknown>,
	faces: [] as Record<string, unknown>[],
	/** The record is still on its way. */
	waits: false
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, canSave: false } }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), beforeNavigate: vi.fn() }));
vi.mock('$app/state', () => ({
	page: { route: { id: '/browse' }, url: new URL('http://localhost/browse'), state: {} }
}));
vi.mock('$lib/capture/copy-out', async (importActual) => ({
	...(await importActual<typeof import('$lib/capture/copy-out')>()),
	saveToDevice: vi.fn(async () => {}),
	dragOut: vi.fn(() => true)
}));
vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string) => {
			if (path === '/records/fields') return { subjects: {} };
			if (path.endsWith('/organize')) return { ...served.organize };
			if (path.endsWith('/faces')) return { faces: served.faces, looked: true };
			if (path === '/collections' || path === '/photo-sets' || path === '/songs')
				return { items: [] };
			if (path === '/library/roots') return { roots: [{ id: 'root-1', name: 'Pictures' }] };
			if (path === '/library/folders')
				return { folders: [{ id: 'f-1', root_id: 'root-1', name: 'Pictures', rel_path: '' }] };
			if (path === '/sharing/groups/on') return { groups: [] };
			if (/^\/assets\/[^/]+$/.test(path)) {
				if (served.waits) await new Promise(() => {});
				return { ...served.file, id: path.split('/')[2] };
			}
			return [];
		}),
		post: vi.fn(async (path: string) =>
			path.endsWith('/playback')
				? { route: 'direct', streamable: true, url: '/api/clip', reason: '', qualities: [] }
				: { changed: 1, skipped: 0, reason: null }
		),
		put: vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => ({
			asset_id: path.split('/')[2],
			favorite: false,
			rating: null,
			o_count: path.endsWith('/o-count') ? 5 : 4,
			...options?.body
		})),
		del: vi.fn(async () => ({}))
	}
}));

import AssetView from './AssetView.svelte';
import { api } from '$lib/api/client';
import { dragOut, saveToDevice } from '$lib/capture/copy-out';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { pictureUp } from '$lib/design/testing-picture';
import { abLoop } from '$lib/player/loop.svelte';
import { screenOffer, type Surface } from '$lib/remote/offer.svelte';
import { commanded } from '$lib/shell/shortcuts';

vi.setConfig({ testTimeout: 30_000 });

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let offered: Surface | null = null;

beforeEach(() => {
	served.file = {
		media_type: 'image',
		filename: 'beach.jpg',
		original_filename: 'beach.jpg',
		concealed: false,
		favorite: false,
		rating: null,
		o_count: 4,
		hidden: false,
		hidden_here: false,
		shared: false,
		restricted: false,
		shared_here: false,
		restricted_here: false,
		added_at: 1_700_000_000,
		duration_ms: null,
		width: 1920,
		height: 1080,
		enriched: [],
		enriched_by: [],
		links: [],
		playback_repair: null,
		sprite: null,
		art: null
	};
	served.organize = {
		can_organize: true,
		copies: [],
		reason: null,
		undo_kind: null,
		undo_move_id: null
	};
	served.faces = [];
	served.waits = false;
	offered = null;
	vi.spyOn(screenOffer, 'offer').mockImplementation((surface) => {
		offered = surface;
		return () => (offered = null);
	});
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	phoneWidth.yes = false;
	abLoop.clear();
	vi.clearAllMocks();
	vi.mocked(screenOffer.offer).mockRestore();
});

async function eventually(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

async function open(props: Partial<ComponentProps<typeof AssetView>> = {}) {
	mounted = mount(AssetView, { target: host, props: { id: 'a-1', ...props } });
	if (served.waits) return flushSync();
	await eventually(() => expect(host.querySelector('.stage')).not.toBeNull());
	pictureUp(host);
}

const words = (node: Element | null | undefined) =>
	(node?.textContent ?? '')
		.replace(/[\uE000-\uF8FF]/g, '')
		.replace(/\s+/g, ' ')
		.trim();
const labelled = (label: string) =>
	[...host.querySelectorAll('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === label
	);
const rows = () => [
	...([...document.querySelectorAll('[role="menu"]')]
		.at(-1)
		?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? [])
];
const row = (label: string) => rows().find((one) => words(one) === label);
const recordReads = () => vi.mocked(api.get).mock.calls.filter(([path]) => path === '/assets/a-1');

/** Open the menu behind a button, once it holds the row, and give back that row. */
async function rowBehind(door: string, label: string) {
	await eventually(() => expect(labelled(door), `no ${door}`).toBeDefined());
	labelled(door)!.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await eventually(() =>
		expect(row(label), `no ${label} among ${rows().map(words).join(' / ')}`).toBeDefined()
	);
	return row(label)!;
}

describe('the Options menu', () => {
	it('renames the file, then reads it again under its new name', async () => {
		await open();
		(await rowBehind('Options for this file', 'Rename')).click();
		await eventually(() => expect(document.querySelector('#rename-file input')).not.toBeNull());
		const box = document.querySelector<HTMLInputElement>('#rename-file input')!;
		expect(box.value).toBe('beach.jpg');
		box.value = 'harbour.jpg';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		vi.mocked(api.post).mockResolvedValueOnce({ filename: 'harbour.jpg', move_id: 'm-1' });
		served.file.filename = 'harbour.jpg';
		document
			.querySelector('#rename-file')!
			.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));

		await eventually(() => expect(words(host.querySelector('.named'))).toContain('harbour.jpg'));
		expect(api.post).toHaveBeenCalledWith('/assets/a-1/rename', { body: { name: 'harbour.jpg' } });
	});

	it.each([
		['at a desk', false, 'Options for this file'],
		['on a phone', true, 'More for this file']
	])('opens the editor on this file %s', async (_where, onphone, door) => {
		phoneWidth.yes = onphone;
		await open();
		(await rowBehind(door, 'Modify')).click();

		await eventually(() =>
			expect(words(document.querySelector('[role="alertdialog"]'))).toContain('Modify this picture')
		);
	});

	it('takes the last move back, naming what it undoes', async () => {
		Object.assign(served.organize, { undo_kind: 'move', undo_move_id: 'm-9' });
		await open();
		(await rowBehind('Options for this file', 'Undo move')).click();

		await eventually(() => expect(api.post).toHaveBeenCalledWith('/moves/m-9/undo', {}));
	});

	it('leaves Rename and the undo out where the file cannot be organized', async () => {
		Object.assign(served.organize, { can_organize: false, undo_kind: 'move', undo_move_id: 'm-9' });
		await open();
		await rowBehind('Options for this file', 'Remove');

		expect(row('Rename')).toBeUndefined();
		expect(row('Undo move')).toBeUndefined();
	});
});

describe('Add to', () => {
	it('reads the file again when the server leaves its heart as it was', async () => {
		await open();
		const before = recordReads().length;
		const heart = await rowBehind('Add to', 'Favorites');
		vi.mocked(api.post).mockResolvedValueOnce({ changed: 0, skipped: 1, reason: 'It is gone.' });
		heart.click();

		await eventually(() => expect(recordReads().length).toBeGreaterThan(before));
		expect(api.post).toHaveBeenCalledWith('/assets/favorite', {
			body: { asset_ids: ['a-1'], favorite: true }
		});
	});
});

describe("a phone's bar", () => {
	it('opens sharing on the file', async () => {
		phoneWidth.yes = true;
		await open();
		await eventually(() => expect(labelled('Share')).toBeDefined());
		labelled('Share')!.click();

		await eventually(() =>
			expect(words(document.querySelector('[role="dialog"]'))).toContain('beach.jpg')
		);
	});

	it('offers the places a file can go behind one square and the rest behind another', async () => {
		phoneWidth.yes = true;
		await open();
		await rowBehind('Add to', 'Collection');
		expect(row('Remove')).toBeUndefined();
	});

	it('renames from its dots', async () => {
		phoneWidth.yes = true;
		await open();
		(await rowBehind('More for this file', 'Rename')).click();

		await eventually(() => expect(document.querySelector('#rename-file input')).not.toBeNull());
	});
});

describe('Ctrl-S', () => {
	function save() {
		const event = new KeyboardEvent('keydown', { key: 's', ctrlKey: true, cancelable: true });
		window.dispatchEvent(event);
		return event.defaultPrevented;
	}

	it("saves the open file in place of the browser's own save", async () => {
		await open();

		expect(save()).toBe(true);
		expect(saveToDevice).toHaveBeenCalledTimes(1);
		expect(saveToDevice).toHaveBeenCalledWith(expect.objectContaining({ id: 'a-1' }));
	});

	it('saves nothing before the file is known', async () => {
		served.waits = true;
		await open();
		expect(words(host)).toBe('Loading\u2026');

		save();
		expect(saveToDevice).not.toHaveBeenCalled();
	});
});

describe('dragging the picture out', () => {
	it.each([
		['its name', 'beach.jpg', 'beach.jpg'],
		['its id where it has no name', null, 'a-1']
	])('carries the file under %s', async (_what, filename, carried) => {
		Object.assign(served.file, { filename, original_filename: null });
		await open();
		host.querySelector('.stage img')!.dispatchEvent(new Event('dragstart', { bubbles: true }));

		expect(dragOut).toHaveBeenCalledWith(expect.anything(), { id: 'a-1', filename: carried });
	});
});

describe('the arrows on a picture', () => {
	const press = (key: string) => {
		const event = new KeyboardEvent('keydown', { key, cancelable: true });
		window.dispatchEvent(event);
		return event.defaultPrevented;
	};

	it('step each way, and are left alone with nowhere to go', async () => {
		const onnext = vi.fn();
		await open({ onnext });

		expect(press('ArrowRight')).toBe(true);
		expect(onnext).toHaveBeenCalledTimes(1);
		expect(press('ArrowLeft')).toBe(false);
		expect(onnext).toHaveBeenCalledTimes(1);
	});
});

describe('the file offered to a phone', () => {
	it('takes the heart and the O counter, and says where both stand', async () => {
		await open();
		const surface = offered!;
		expect(surface.state()).toMatchObject({ favorite: false, count: 4 });

		expect(commanded(surface.actions, 'player.favorite', null)).toBe(true);
		await eventually(() => expect(surface.state()).toMatchObject({ favorite: true }));
		expect(commanded(surface.actions, 'player.favorite', 0)).toBe(true);
		await eventually(() => expect(surface.state()).toMatchObject({ favorite: false }));

		expect(commanded(surface.actions, 'player.count', null)).toBe(true);
		await eventually(() => expect(surface.state()).toMatchObject({ count: 5 }));
		expect(api.put).toHaveBeenLastCalledWith('/assets/a-1/o-count', { body: { change: 'up' } });
	});

	it('answers neither for a key, which the desk already hears', async () => {
		await open();
		const { 'player.favorite': favorite, 'player.count': count } = offered!.actions as Record<
			string,
			(asked: { key: KeyboardEvent; value: null }) => boolean
		>;
		const key = new KeyboardEvent('keydown', { key: 'f' });

		expect(favorite({ key, value: null })).toBe(false);
		expect(count({ key, value: null })).toBe(false);
		expect(api.put).not.toHaveBeenCalled();
	});

	it('offers no heart and no count for a hidden file', async () => {
		served.file.concealed = true;
		await open();

		expect(commanded(offered!.actions, 'player.favorite', null)).toBe(false);
		expect(offered!.state()).not.toHaveProperty('favorite');
		expect(offered!.state()).not.toHaveProperty('count');
	});

	it('hands up the clip itself for a clip', async () => {
		Object.assign(served.file, { media_type: 'video', duration_ms: 60_000 });
		await open();

		expect(offered!.state()).toMatchObject({ file: 'a-1' });
		expect(Object.keys(offered!.actions)).toContain('player.playPause');
	});
});

describe('where a clip starts', () => {
	beforeEach(() => {
		Object.assign(served.file, { media_type: 'video', duration_ms: 60_000 });
	});

	it('repeats the stretch it was opened on, in seconds', async () => {
		await open({ startAt: 2_000, playUntil: 5_500 });

		expect(abLoop.owns('a-1')).toBe(true);
		expect([abLoop.a, abLoop.b]).toEqual([2, 5.5]);
	});

	it('drops a loop left on it when opened whole', async () => {
		abLoop.arm('a-1', 1, 3);
		await open();

		expect(abLoop.running).toBe(false);
	});

	it('goes to the moment of a face that is pressed', async () => {
		served.faces = [
			{
				track_id: 't-1',
				asset_id: 'a-1',
				person_id: null,
				person_name: null,
				started_ms: 0,
				ended_ms: 9_000,
				picture_ms: 7_000,
				art: null,
				pile_id: null,
				pile_status: null
			}
		];
		await open();
		await eventually(() => expect(host.querySelector('video')).not.toBeNull());
		const clip = host.querySelector('video')!;
		Object.defineProperty(clip, 'duration', { configurable: true, value: 60 });
		clip.dispatchEvent(new Event('loadedmetadata'));
		await eventually(() => expect(labelled('Play from 0:07')).toBeDefined());
		expect(clip.currentTime).toBe(0);

		labelled('Play from 0:07')!.click();

		await eventually(() => expect(clip.currentTime).toBe(7));
	});
});

describe('a right-click on the picture', () => {
	const pressed = () => {
		const press = new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 40 });
		host.querySelector('.stage img, .stage')!.dispatchEvent(press);
		return press;
	};
	const labels = () => rows().map(words);

	it("opens the file's own menu, in place of the browser's", async () => {
		await open();
		expect(pressed().defaultPrevented).toBe(true);
		await eventually(() => expect(labels()).toContain('Remove'));
		expect(labels()).toEqual(expect.arrayContaining(['Copy link', 'Modify']));

		row('Modify')!.click();
		await eventually(() =>
			expect(words(document.querySelector('[role="alertdialog"]'))).toContain('Modify this picture')
		);
	});

	it('is drawn on a stage that fills the screen, with only what finishes there', async () => {
		await open();
		const stage = host.querySelector('.stage')!;
		Object.defineProperty(document, 'fullscreenElement', { value: stage, configurable: true });
		try {
			pressed();
			await eventually(() => expect(labels()).toContain('Copy link'));
			expect(stage.contains(rows()[0])).toBe(true);
			expect(labels()).not.toContain('Remove');
			expect(labels()).not.toContain('Modify');
		} finally {
			Reflect.deleteProperty(document, 'fullscreenElement');
		}
	});

	it('offers nothing about a hidden file', async () => {
		served.file.concealed = true;
		await open();
		pressed();
		flushSync();
		expect(document.querySelector('[role="menu"]')).toBeNull();
	});
});

describe('a clip that skips badly', () => {
	it('says so over the picture, with the way to the setting', async () => {
		Object.assign(served.file, {
			media_type: 'video',
			duration_ms: 60_000,
			playback_repair: 'off'
		});
		await open();
		await eventually(() =>
			expect(labelled('Why skipping through this file is jerky')).toBeDefined()
		);

		await eventually(() =>
			expect(document.querySelector('a.setting-link')?.getAttribute('href')).toContain(
				'performance.repair_playback'
			)
		);
		expect(words(document.body)).toContain('Skipping through this file may be jerky.');
	});
});
