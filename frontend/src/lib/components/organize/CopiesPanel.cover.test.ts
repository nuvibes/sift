/* The exact duplicates through their real store: what stands before the first answer and after a
 * read that fails, a page confirm the server refuses, and the ways into one file. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import CopiesPanel from './CopiesPanel.svelte';

const mocks = vi.hoisted(() => ({
	at: { url: new URL('http://sift.test/organize/copies') },
	get: vi.fn(),
	post: vi.fn(),
	show: vi.fn(),
	open: vi.fn()
}));

vi.mock('$app/state', () => ({
	page: {
		params: {},
		state: {},
		get url() {
			return mocks.at.url;
		}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/player/asset-view', () => ({ openAsset: mocks.open }));
/* The bar that removes extra copies by itself is a screen of its own. */
vi.mock('./ExtraCopiesBar.svelte', () => ({ default: () => ({}) }));

const copy = (id: string, bytes: number) => ({
	location_id: id,
	root_id: 'r1',
	rel_path: `${id}.mp4`,
	filename: `${id}.mp4`,
	size_bytes: bytes,
	path: `videos/${id}.mp4`
});

const asset = (id: string) => ({
	asset_id: id,
	media_type: 'video',
	width: 1920,
	height: 1080,
	duration_ms: 1000,
	copies: [copy(`${id}-large`, 2000), copy(`${id}-small`, 1000)],
	reclaimable_bytes: 1000,
	art: null
});

const listing = (...ids: string[]) => ({
	assets: ids.map(asset),
	total: ids.length,
	total_reclaimable_bytes: 1000 * ids.length,
	concealed: 0,
	offset: 0
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.at = reactiveProps({ url: new URL('http://sift.test/organize/copies') });
	mocks.get.mockResolvedValue(listing('a', 'b'));
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (drawn) void unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw() {
	drawn = mount(CopiesPanel, { target: host }) as Record<string, unknown>;
	flushSync();
	await settle();
}

async function press(label: string) {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);
	expect(found, `no button says ${label}`).toBeTruthy();
	found?.click();
	await settle();
}

const alerts = () => [...host.querySelectorAll('[role="alert"]')].map(words);

describe('before there is a list', () => {
	it('holds the place while the first read is out, and claims nothing', async () => {
		let land = (_answer: unknown) => {};
		mocks.get.mockReturnValue(new Promise((done) => (land = done)));
		await draw();
		expect(host.querySelector('.bone')).not.toBeNull();
		expect(host.textContent).not.toContain('No exact duplicates');
		expect(alerts()).toEqual([]);

		land(listing());
		await settle();
		expect(host.querySelector('.bone')).toBeNull();
		expect(host.textContent).toContain('No exact duplicates');
	});

	it('says the list could not be loaded, never that there are none', async () => {
		mocks.get.mockRejectedValue(new ApiError(500, 'Server Error', 'The library is busy.'));
		await draw();

		expect(alerts()).toContain(
			"Exact duplicates couldn't be loaded. Reload the page to try again."
		);
		expect(host.textContent).not.toContain('No exact duplicates');
	});
});

it("says why a page of copies was not deleted, in the server's words, and keeps the page", async () => {
	mocks.post.mockRejectedValue(new ApiError(409, 'Conflict', 'A scan is reading these files.'));
	await draw();
	const reads = mocks.get.mock.calls.length;

	await press('Delete the 2 extra copies on this page');
	await press('Delete 2 copies');

	expect(mocks.post.mock.calls).toEqual([
		[
			'/reclaim/release-many',
			{
				body: {
					releases: [
						{ asset_id: 'a', location_id: 'a-small' },
						{ asset_id: 'b', location_id: 'b-small' }
					]
				}
			}
		]
	]);
	expect(alerts()).toEqual(['A scan is reading these files.']);
	expect(mocks.show).not.toHaveBeenCalled();
	expect(mocks.get).toHaveBeenCalledTimes(reads);
	expect(host.querySelectorAll('.group')).toHaveLength(2);
});

it('opens the file from the picture of any of its copies', async () => {
	await draw();

	await press('Open b-small.mp4');

	expect(mocks.open.mock.calls).toEqual([['b', []]]);
});

it('brings the row the address points at into view once, and the next one it is pointed at', async () => {
	const seen: string[] = [];
	Object.defineProperty(Element.prototype, 'scrollIntoView', {
		configurable: true,
		value(this: Element) {
			seen.push(this.id);
		}
	});
	await draw();
	mocks.at.url = new URL('http://sift.test/organize/copies#copy-b');
	await settle();
	expect(seen).toEqual(['copy-b']);

	mocks.at.url = new URL('http://sift.test/organize/copies?from=a#copy-b');
	await settle();
	expect(seen).toEqual(['copy-b']);

	mocks.at.url = new URL('http://sift.test/organize/copies#copy-a');
	await settle();
	expect(seen).toEqual(['copy-b', 'copy-a']);
	Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});
