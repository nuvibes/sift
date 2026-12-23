// SPDX-License-Identifier: AGPL-3.0-or-later
/* The download folder offer where something goes wrong: the default not read, the library folder
 * not found, and the folder refused. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, put: mocks.put, del: vi.fn() }
}));

import { ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import DownloadFolderOffer from './DownloadFolderOffer.svelte';
import { Library, type Root } from './library.svelte';

const ROOT = { id: 'r1', name: 'media', path: 'D:\\media' } as Root;
const TOP = { id: 'top', root_id: 'r1', parent_id: null, name: 'media' } as Library['folders'][0];

let mounted: Record<string, unknown> | null = null;
let library: Library;

beforeEach(() => {
	mocks.get.mockReset().mockResolvedValue({ default: { dest_folder_id: null } });
	mocks.post.mockReset();
	mocks.put.mockReset();
	library = new Library();
	library.loading = false;
	library.canManage = true;
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
});

const create = () =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => words(one) === 'Create this folder'
	);

/** The library gains its first folder, whose own row in the tree is `folders`. */
async function firstFolder(folders: Library['folders']): Promise<void> {
	mounted = mount(DownloadFolderOffer, { target: document.body, props: { library } });
	flushSync();
	library.folders = folders;
	library.roots = [ROOT];
	flushSync();
	await vi.waitFor(() => expect(mocks.get).toHaveBeenCalledWith('/site-options'));
}

async function pressCreate(): Promise<string> {
	await vi.waitFor(() => {
		flushSync();
		expect(create()).toBeDefined();
	});
	create()!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="alert"]')).not.toBeNull();
	});
	return words(document.querySelector('[role="alert"]'));
}

it('offers nothing where the default in use could not be read', async () => {
	mocks.get.mockRejectedValue(new Error('no'));
	await firstFolder([TOP]);
	await Promise.allSettled(mocks.get.mock.results.map((one) => one.value));
	flushSync();
	expect(create()).toBeUndefined();
});

it('sends a person to Settings where the library folder is not in the tree', async () => {
	await firstFolder([]);
	expect(await pressCreate()).toContain(
		"Sift couldn't find that library folder. Choose a download folder in Settings > Downloads instead."
	);
	expect(mocks.post).not.toHaveBeenCalled();
});

it("says the server's reason and keeps the offer, or its own words where it gave none", async () => {
	mocks.post.mockRejectedValueOnce(new ApiError(409, 'Conflict', 'The disk is full.'));
	await firstFolder([TOP]);
	expect(await pressCreate()).toContain('The disk is full.');
	expect(create()?.disabled, 'it can be pressed again').toBe(false);

	mocks.post.mockRejectedValueOnce(new Error('dropped'));
	create()!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(words(document.querySelector('[role="alert"]'))).toContain(
			"couldn't create the Sift Downloads folder. Try again, or choose another folder."
		);
	});
	expect(mocks.put).not.toHaveBeenCalled();
});
