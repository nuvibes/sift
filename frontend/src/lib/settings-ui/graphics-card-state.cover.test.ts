/* Asking for GPU support and deleting it: what is held afterwards, and when either is refused. */

import { afterEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	post: vi.fn(),
	del: vi.fn(),
	watch: { running: false, follow: vi.fn(), couldNotStart: vi.fn() }
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post: mocks.post, del: mocks.del }
}));
vi.mock('$lib/jobs/accelerator.svelte', () => ({ accelWatch: mocks.watch }));

import { ApiError } from '$lib/api/client';
import { COPY } from './GraphicsCard.search';
import { GraphicsCardState } from './graphics-card-state.svelte';

function card(installed: boolean) {
	return {
		already_capable: false,
		device_checking: false,
		card: null,
		download_bytes: 1,
		installed,
		job_id: null,
		peak_bytes: 1,
		supported: true,
		version: '1.0'
	};
}

afterEach(() => {
	vi.resetAllMocks();
});

it.each([
	[
		"the server's own reason",
		new ApiError(409, 'Conflict', 'The disk is full.'),
		'The disk is full.'
	],
	['that it could not start', new Error('offline'), COPY.install.cannotStart]
])('says %s when the download is refused, following nothing', async (_said, error, words) => {
	mocks.post.mockRejectedValue(error);
	await new GraphicsCardState().install();
	expect(mocks.watch.couldNotStart).toHaveBeenCalledExactlyOnceWith(words);
	expect(mocks.watch.follow).not.toHaveBeenCalled();
});

it('takes the support as gone once it is deleted, with the last test of it', async () => {
	let gone: (answer: unknown) => void = () => {};
	mocks.del.mockReturnValue(new Promise((resolve) => (gone = resolve)));
	const state = new GraphicsCardState();
	state.accel = card(true);
	state.tested = { works: true, problem: null };
	expect(state.removable).toBe(true);

	const removed = state.remove();
	expect(state.removing).toBe(true);
	expect(state.tested).toBeNull();
	gone(card(false));
	await removed;

	expect(mocks.del).toHaveBeenCalledExactlyOnceWith('/performance/accelerator');
	expect(state.removing).toBe(false);
	expect(state.removable).toBe(false);
});

it('keeps the support it has when deleting it is refused, and hands the refusal on', async () => {
	mocks.del.mockRejectedValue(new Error('in use'));
	const state = new GraphicsCardState();
	state.accel = card(true);

	await expect(state.remove()).rejects.toThrow('in use');
	expect(state.removing).toBe(false);
	expect(state.removable).toBe(true);
});
