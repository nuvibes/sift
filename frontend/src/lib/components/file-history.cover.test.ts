/* Taking one event of a file's history back: what is asked, what is said, and that one press is
 * one undo. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { FileHistory } from './file-history.svelte';

const mocks = vi.hoisted(() => ({ undoAt: vi.fn(), historyOfAsset: vi.fn(), show: vi.fn() }));

vi.mock('$lib/api/history', () => ({
	undoAt: mocks.undoAt,
	historyOfAsset: mocks.historyOfAsset
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

type Door = Parameters<FileHistory['undo']>[0];
const MOVE: Door = { kind: 'move', id: 'm1' };
const RENAME: Door = { kind: 'tag_rename', id: 'r1' };

let history: FileHistory;
let reload: ReturnType<typeof vi.fn<() => Promise<void>>>;

beforeEach(() => {
	history = new FileHistory();
	reload = vi.fn(async () => {});
	mocks.undoAt.mockResolvedValue(null);
});

afterEach(() => {
	history.stop();
	vi.resetAllMocks();
});

describe('undoing one event', () => {
	it('takes it back, reads the file again, and says nothing when all of it came back', async () => {
		await history.undo(MOVE, reload);

		expect(mocks.undoAt.mock.calls).toEqual([[MOVE]]);
		expect(reload).toHaveBeenCalledTimes(1);
		expect(mocks.show).not.toHaveBeenCalled();
		expect(history.undoing).toBeNull();
	});

	it("says the server's words for the part that could not come back", async () => {
		mocks.undoAt.mockResolvedValue('One file was deleted since, so it stays out.');

		await history.undo(MOVE, reload);

		expect(mocks.show.mock.calls).toEqual([['One file was deleted since, so it stays out.']]);
		expect(reload).toHaveBeenCalledTimes(1);
	});

	it('marks the row until the file has been read again, and ignores a second press', async () => {
		let landed = () => {};
		reload.mockReturnValue(new Promise((done) => (landed = done)));

		const first = history.undo(MOVE, reload);
		await vi.waitFor(() => expect(reload).toHaveBeenCalled());
		expect(history.undoing).toBe('m1');

		await history.undo(RENAME, reload);
		expect(mocks.undoAt).toHaveBeenCalledTimes(1);
		expect(history.undoing).toBe('m1');

		landed();
		await first;
		expect(history.undoing).toBeNull();
	});

	it('says so when the server refuses, reads nothing again, and may be pressed again', async () => {
		mocks.undoAt.mockRejectedValueOnce(new Error('refused'));

		await history.undo(MOVE, reload);

		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't undo the change", { tone: 'error', failure: expect.anything() }]
		]);
		expect(reload).not.toHaveBeenCalled();
		expect(history.undoing).toBeNull();

		await history.undo(MOVE, reload);
		expect(reload).toHaveBeenCalledTimes(1);
	});
});
