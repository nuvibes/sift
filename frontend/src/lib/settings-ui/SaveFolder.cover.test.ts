import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import SaveFolder from './SaveFolder.svelte';
import { COPY as PANE } from './StorageFolders.search';

const COPY = PANE.saveFolder;

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

afterEach(() => {
	delete window.sift;
});

const button = (label: string) =>
	[...document.querySelectorAll('button')].find((one) => words(one) === label);
const path = () => document.querySelector('.path')?.textContent;

it('shows the folder picked, and offers the way back only while one is', async () => {
	const downloads = { path: 'C:\\Downloads', chosen: false };
	const chooseDownloadFolder = vi.fn(async (reset: null | true) =>
		reset ? { path: 'D:\\harbor', chosen: true } : downloads
	);
	window.sift = {
		downloadFolder: async () => downloads,
		chooseDownloadFolder
	} as unknown as typeof window.sift;
	drawn = mount(SaveFolder, { target: document.body }) as Record<string, unknown>;
	await until(() => path() === downloads.path);
	expect(button(COPY.reset)).toBeUndefined();

	button(COPY.choose)!.click();
	await until(() => path() === 'D:\\harbor');

	button(COPY.reset)!.click();
	await until(() => path() === downloads.path);
	expect(button(COPY.reset)).toBeUndefined();
	expect(chooseDownloadFolder.mock.calls).toEqual([[true], [null]]);
});
