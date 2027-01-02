import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import ServerStorageFolders from './ServerStorageFolders.svelte';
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

const measured = {
	data_dir: 'C:\\library',
	cache_dir: 'C:\\pictures',
	data_bytes: 3_000_000_000,
	cache_bytes: 512_000_000,
	measured_at: 1_700_000_000,
	measuring: false,
	last_move: null
};
const storage = vi.fn<() => Promise<object>>();

beforeEach(() => {
	storage.mockReset();
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/desktop/storage') return (await storage()) as never;
		return {
			entries: [],
			breadcrumb: [],
			path: null,
			file_count: 0,
			nothing_granted: false,
			writable: true,
			read_only_mount: false
		} as never;
	});
});

afterEach(() => {
	vi.useRealTimers();
});

function draw(): void {
	drawn = mount(ServerStorageFolders, {
		target: document.body,
		props: { machine: 'harbor-pc' }
	}) as Record<string, unknown>;
}

const text = () => words(document.body);

it('asks for the sizes a second later while they are measured, and keeps its rows if that fails', async () => {
	vi.useFakeTimers();
	storage
		.mockResolvedValueOnce({ ...measured, measured_at: null, measuring: true })
		.mockRejectedValue(new Error('no answer'));
	draw();
	await vi.advanceTimersByTimeAsync(0);
	flushSync();
	expect(text()).toContain(COPY.measuring);

	await vi.advanceTimersByTimeAsync(1000);
	flushSync();
	expect(storage).toHaveBeenCalledTimes(2);
	expect(text()).toContain('C:\\pictures');
	expect(text()).toContain(COPY.measuring);
});

it('shows the sizes in place of Measuring once the next read has them, and asks no more', async () => {
	vi.useFakeTimers();
	storage
		.mockResolvedValueOnce({ ...measured, measured_at: null, measuring: true })
		.mockResolvedValue(measured);
	draw();
	await vi.advanceTimersByTimeAsync(0);
	flushSync();
	await vi.advanceTimersByTimeAsync(1000);
	flushSync();

	expect(text()).toContain('3.0 GB');
	expect(text()).toContain('512 MB');
	expect(text()).not.toContain(COPY.measuring);
	await vi.advanceTimersByTimeAsync(10_000);
	expect(storage).toHaveBeenCalledTimes(2);
});

it('names the old folder the last move left on that computer', async () => {
	storage.mockResolvedValue({
		...measured,
		last_move: { ok: true, refusal: null, left: ['C:\\old\\data'] }
	});
	draw();

	await until(() => text().includes(COPY.left(['C:\\old\\data'])));
});

it('opens the folders of that computer from the press beside the generated pictures too', async () => {
	storage.mockResolvedValue(measured);
	draw();
	const presses = await until(() => {
		const found = [...document.querySelectorAll('button')].filter(
			(one) => words(one) === COPY.move
		);
		return found.length === 2 && found;
	});
	presses[1].click();

	const sheet = await until(() => document.querySelector('[role="dialog"]'));
	expect(sheet.textContent).toContain(COPY.server.title);
	expect(api.get).toHaveBeenLastCalledWith('/library/browse', { query: { scope: 'machine' } });
});
