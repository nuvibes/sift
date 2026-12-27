/* What the Backup pane holds when the server refuses, or stops answering part way. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), show: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, put: mocks.put }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

import { ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { Backup, type KeepingView } from './backup-state.svelte';

function keeping(...names: string[]): KeepingView {
	return {
		folder: 'D:/backups',
		readable: true,
		kept: [],
		going: names.map((name) => ({ name, taken_at: 1_700_000_000, size_bytes: 300, reason: null })),
		going_bytes: 300 * names.length
	};
}

beforeEach(() => {
	vi.useFakeTimers();
});

afterEach(() => {
	vi.useRealTimers();
	vi.resetAllMocks();
});

it('ends quietly when the result of a finished backup cannot be read, but lists what is there', async () => {
	const listed = {
		name: 'sift-backup-a.zip',
		path: 'D:/backups/sift-backup-a.zip',
		taken_at: 1_700_000_000,
		size_bytes: 300,
		saved: true
	};
	mocks.post.mockResolvedValue({ job_id: 'j1' });
	mocks.get.mockImplementation(async (path: string, options?: { query?: { limit?: number } }) => {
		if (path === '/backup/unmarked') {
			return { backups: [listed], recycle_bin: false, folder: 'D:/backups' };
		}
		if (path === '/backup/kept') return keeping();
		// The follow asks for a page of tasks; the look at how it ended asks for one.
		if (options?.query?.limit === 1) throw new Error('offline');
		return { jobs: [{ id: 'j1', state: 'done', progress: 1 }], total: 1 };
	});
	const view = new Backup();
	await view.exportNow();
	expect(view.exporting).toBe(true);

	await vi.advanceTimersByTimeAsync(2000);

	expect(view.exporting).toBe(false);
	expect(view.unmarked).toEqual([listed]);
	expect(view.saved).toBeNull();
	expect(mocks.show).not.toHaveBeenCalled();
});

it.each([
	[
		"in the server's words",
		new ApiError(409, 'Conflict', 'The folder is away.'),
		'The folder is away.'
	],
	['as Sift not being reached', new Error('offline'), UNREACHABLE]
])(
	'goes back to the saved figures when what they would delete cannot be read, said %s',
	async (_said, error, words) => {
		mocks.get.mockRejectedValue(error);
		const view = new Backup();
		await view.changeFigure('daily', 2);

		expect(view.pending).toBeNull();
		expect(view.daily).toBe(7);
		expect(mocks.put).not.toHaveBeenCalled();
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(words, {
			tone: 'error',
			failure: expect.anything()
		});
	}
);

it('says nothing about a figure nobody is waiting on any more', async () => {
	let fail: (why: Error) => void = () => {};
	mocks.get.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)));
	const view = new Backup();
	const older = view.changeFigure('daily', 2);

	mocks.get.mockResolvedValueOnce(keeping('sift-backup-a.zip'));
	await view.changeFigure('daily', 3);
	fail(new Error('offline'));
	await older;

	expect(mocks.show).not.toHaveBeenCalled();
	expect(view.pending?.daily).toBe(3);
	expect(view.preview?.going).toHaveLength(1);
});

it('lists again what would go when the folder changed before the press, and says why', async () => {
	mocks.get.mockResolvedValueOnce(keeping('sift-backup-a.zip'));
	const view = new Backup();
	await view.changeFigure('daily', 2);

	mocks.post.mockRejectedValue(
		new ApiError(409, 'Conflict', 'The folder holds other backups now.')
	);
	mocks.get.mockResolvedValueOnce(keeping('sift-backup-a.zip', 'sift-backup-b.zip'));
	await view.deleteListed();

	expect(view.problem).toBe('The folder holds other backups now.');
	expect(view.done).toBeNull();
	expect(view.busy).toBe(false);
	expect(view.daily).toBe(7);
	expect(view.pending?.daily).toBe(2);
	expect(view.preview?.going.map((one) => one.name)).toEqual([
		'sift-backup-a.zip',
		'sift-backup-b.zip'
	]);
});
