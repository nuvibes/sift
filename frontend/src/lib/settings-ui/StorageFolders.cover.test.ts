import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { revealSetting } from './settings-anchor.svelte';
import StorageFolders from './StorageFolders.svelte';
import { COPY } from './StorageFolders.search';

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

beforeEach(() => {
	document.body.innerHTML = '<div class="section-body"></div>';
	vi.spyOn(api, 'get').mockRejectedValue(new Error('no answer'));
});

afterEach(() => {
	delete window.sift;
});

function draw(): void {
	drawn = mount(StorageFolders, {
		target: document.querySelector('.section-body')!
	}) as Record<string, unknown>;
	flushSync();
}

it.each(['library.storage_folders', 'library.save_folder'])(
	'tells a search for %s from a browser that the row is in the app',
	async (key) => {
		const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
		draw();

		await expect(revealSetting(key)).resolves.toBe(false);

		expect(JSON.stringify(show.mock.calls)).toContain(JSON.stringify(COPY.inTheApp).slice(1, -1));
	}
);

it('moves both folders from the press beside the generated pictures too', async () => {
	const moveStorage = vi.fn(async () => ({ ok: true as const }));
	const storage = vi.fn(async () => ({
		dataDir: 'D:\\library',
		cacheDir: 'D:\\pictures',
		dataBytes: 3_000_000_000,
		cacheBytes: 512_000_000,
		measuredAt: 1_700_000_000_000,
		measuring: false
	}));
	window.sift = { moveStorage, storage } as unknown as typeof window.sift;
	const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
	draw();

	const presses = await until(() => {
		const found = [...document.querySelectorAll('button')].filter(
			(one) => words(one) === COPY.move
		);
		return found.length === 2 && found;
	});
	presses[1].click();

	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith(COPY.moved, { tone: 'success' })
	);
	expect(moveStorage).toHaveBeenCalledOnce();
	expect(storage).toHaveBeenCalledTimes(2);
});
