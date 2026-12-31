/* One chain of look-alike files: each file opened among the rest, one kept and the others deleted,
 * and a file the vault holds. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { api, ApiError } from '$lib/api/client';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { words } from '$lib/design/testing.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import ChainDetail from './ChainDetail.svelte';

const mocks = vi.hoisted(() => ({ admin: true, open: vi.fn() }));

vi.mock('$app/state', () => ({
	navigating: { to: null },
	page: {
		state: {},
		params: { id: 'phash:a1' },
		url: new URL('http://localhost/organize/duplicates/phash:a1')
	}
}));
vi.mock('$lib/shell/session.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/shell/session.svelte')>();
	Object.defineProperty(real.session, 'isAdmin', { get: () => mocks.admin });
	return real;
});
vi.mock('$lib/player/asset-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/asset-view')>()),
	openAsset: mocks.open
}));

const file = (id: string, over: object = {}) => ({
	id,
	original_filename: `${id}.mp4`,
	concealed: false,
	where: '',
	media_type: 'video',
	size_bytes: 2_000_000,
	width: 1920,
	height: 1080,
	duration_ms: 65_000,
	added_at: null,
	art: null,
	container: 'mp4',
	...over
});

let drawn: Record<string, unknown> | null = null;
/** The files of the chain as the server holds it, and every delete it was sent. */
let files: ReturnType<typeof file>[];
let deleted: unknown[];
let shown: string[];

beforeEach(() => {
	mocks.admin = true;
	files = [file('noon'), file('dusk'), file('rain')];
	deleted = [];
	shown = [];
	vi.spyOn(toasts, 'show').mockImplementation(((said: Parameters<typeof wordsOf>[0]) => {
		shown.push(wordsOf(said));
	}) as never);
	vi.spyOn(api, 'get').mockImplementation(((path: string) => {
		if (path !== '/dedup/groups/phash/a1') return new Promise(() => {});
		if (files.length < 2) return Promise.reject(new ApiError(404, 'gone'));
		return Promise.resolve({ method: 'phash', distance: 3, keeper: null, too_big: true, files });
	}) as never);
	vi.spyOn(api, 'post').mockImplementation((async (
		path: string,
		options: { body: { asset_ids: string[] } }
	) => {
		if (path !== '/assets/delete') return {};
		deleted.push(options.body);
		files = files.filter((one) => !options.body.asset_ids.includes(one.id));
		return { changed: options.body.asset_ids.length, skipped: 0, reason: null };
	}) as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	mocks.open.mockReset();
});

async function settle() {
	for (let turn = 0; turn < 14; turn += 1) await tick();
	flushSync();
}

async function draw() {
	drawn = mount(ChainDetail, { target: document.body }) as Record<string, unknown>;
	await settle();
}

const rows = () => [...document.querySelectorAll<HTMLElement>('.files > .file')];
const named = (label: string, within: ParentNode = document) =>
	[...within.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === label
	);
const dialog = () => document.querySelector<HTMLElement>('[role="alertdialog"]');

async function press(label: string, within?: ParentNode) {
	const button = named(label, within);
	if (!button) throw new Error(`no button reading ${label}`);
	button.click();
	await settle();
}

describe('a file of the chain', () => {
	it('says where it is and what it measures, and opens with the chain to step through', async () => {
		files = [
			file('noon', { where: 'videos/noon.mp4' }),
			file('dusk', { media_type: 'image', duration_ms: null, original_filename: null })
		];
		await draw();

		expect(words(rows()[0].querySelector('.where'))).toBe('videos/noon.mp4');
		expect(words(rows()[0].querySelector('.facts'))).toContain('1:05');
		expect(rows()[1].querySelector('.where')).toBeNull();
		await press('Open noon.mp4');

		expect(mocks.open.mock.calls).toEqual([
			[
				'noon',
				[
					{ id: 'noon', runs: true },
					{ id: 'dusk', runs: false }
				]
			]
		]);
	});

	it('says only that it is hidden while the vault holds it, and does not open', async () => {
		files = [file('noon'), file('dusk', { concealed: true, original_filename: null })];
		await draw();

		const hidden = rows()[1];
		expect(words(hidden)).toBe('Hidden. Unlock Hidden to see this file.');
		expect(hidden.querySelector<HTMLButtonElement>('button.preview')?.disabled).toBe(true);
		expect(words(rows()[0])).not.toContain('Hidden');
	});
});

describe('keeping one', () => {
	it('deletes the rest once that is confirmed, and draws the chain as it is after', async () => {
		files = [file('noon'), file('dusk'), file('rain'), file('snow', { concealed: true })];
		await draw();

		rows()[1].querySelector<HTMLButtonElement>('button:not(.preview)')!.click();
		await settle();
		expect(words(dialog())).toContain('2 files');
		expect(deleted).toEqual([]);

		dialog()!.querySelector<HTMLButtonElement>('.confirm')!.click();
		await settle();

		expect(deleted).toEqual([{ asset_ids: ['noon', 'rain'], mode: 'sift' }]);
		await vi.waitFor(() => {
			flushSync();
			expect(rows()).toHaveLength(2);
		});
		expect(words(rows()[0])).toContain('dusk.mp4');
	});

	it('names the one file that goes, and says the chain is gone with it', async () => {
		files = [file('noon'), file('dusk')];
		await draw();

		await press('Keep noon.mp4 and delete the other 1');
		expect(words(dialog())).toContain('dusk.mp4');
		dialog()!.querySelector<HTMLButtonElement>('.confirm')!.click();
		await settle();

		expect(deleted).toEqual([{ asset_ids: ['dusk'], mode: 'sift' }]);
		expect(shown.join()).toContain('dusk.mp4');
		await vi.waitFor(() => {
			flushSync();
			expect(words(document.body)).toContain("This chain doesn't exist anymore");
		});
	});

	it('deletes nothing when the question is closed', async () => {
		await draw();
		await press('Keep noon.mp4 and delete the other 2');

		await press('Cancel', dialog()!);

		await vi.waitFor(() => {
			flushSync();
			expect(dialog()).toBeNull();
		});
		expect(deleted).toEqual([]);
		expect(rows()).toHaveLength(3);
	});

	it('is not offered to somebody who may not delete', async () => {
		mocks.admin = false;
		await draw();

		expect(rows()).toHaveLength(3);
		expect(words(document.body)).not.toContain('Keep this one');
	});
});
