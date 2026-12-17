/* How big the picked files are: asked once after a run of picks, never an older pick's answer,
 * and nothing at all when the server could not size every file asked about. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ api: { post } }));

import { PickedSize, SIZE_PAUSE_MS } from './picked-size.svelte';

type Sent = { body: { asset_ids: string[] }; signal: AbortSignal };

function answers(size_bytes: number, counted: number) {
	return Promise.resolve({ size_bytes, counted });
}

beforeEach(() => {
	vi.useFakeTimers();
	post.mockReset();
});

afterEach(() => {
	vi.useRealTimers();
});

async function settle(): Promise<void> {
	await vi.advanceTimersByTimeAsync(SIZE_PAUSE_MS);
}

describe('the size of a pick', () => {
	it('asks once, a moment after the last pick, and says the total', async () => {
		post.mockImplementation(() => answers(3_400_000_000, 2));
		const sized = new PickedSize();

		sized.ask(['a']);
		await vi.advanceTimersByTimeAsync(SIZE_PAUSE_MS - 10);
		sized.ask(['a', 'b']);
		expect(sized.asking).toBe(true);
		await settle();

		expect(post).toHaveBeenCalledTimes(1);
		expect((post.mock.calls[0][1] as Sent).body.asset_ids).toEqual(['a', 'b']);
		expect(sized.bytes).toBe(3_400_000_000);
		expect(sized.asking).toBe(false);
	});

	it('does not ask again for the same files in another order', async () => {
		post.mockImplementation(() => answers(10, 2));
		const sized = new PickedSize();
		sized.ask(['a', 'b']);
		await settle();
		sized.ask(['b', 'a', 'a']);
		await settle();

		expect(post).toHaveBeenCalledTimes(1);
		expect(sized.asking).toBe(false);
	});

	it('stops an older answer, which never lands beside a newer pick', async () => {
		let late: (value: { size_bytes: number; counted: number }) => void = () => {};
		/* An answer already on its way when it was stopped still arrives. */
		post.mockImplementationOnce(
			() =>
				new Promise((resolve) => {
					late = resolve;
				})
		);
		post.mockImplementationOnce(() => answers(30, 3));
		const sized = new PickedSize();

		sized.ask(['a', 'b']);
		await settle();
		const first = post.mock.calls[0][1] as Sent;
		sized.ask(['a', 'b', 'c']);

		expect(first.signal.aborted).toBe(true);
		late({ size_bytes: 999, counted: 2 });
		await vi.advanceTimersByTimeAsync(0);
		expect(sized.asking, 'the stopped answer ended the asking').toBe(true);
		expect(sized.bytes, 'the stopped answer was written').toBeUndefined();
		await settle();
		expect(sized.bytes).toBe(30);
	});

	it('says nothing when the server could not size every file asked about', async () => {
		post.mockImplementation(() => answers(1000, 1));
		const sized = new PickedSize();
		sized.ask(['a', 'locked']);
		await settle();

		expect(sized.bytes).toBeUndefined();
		expect(sized.asking).toBe(false);
	});

	it('says nothing when the asking fails', async () => {
		post.mockImplementation(() => Promise.reject(new Error('offline')));
		const sized = new PickedSize();
		sized.ask(['a']);
		await settle();

		expect(sized.bytes).toBeUndefined();
		expect(sized.asking).toBe(false);
	});

	it('splits a pick past the server-s cap and adds the parts up', async () => {
		post.mockImplementation((_path: string, sent: Sent) =>
			answers(sent.body.asset_ids.length, sent.body.asset_ids.length)
		);
		const sized = new PickedSize();
		const thousand = Array.from({ length: 1000 }, (_, at) => `f${String(at).padStart(4, '0')}`);
		sized.ask(thousand);
		await settle();

		expect(post).toHaveBeenCalledTimes(2);
		expect(sized.bytes).toBe(1000);
	});

	it('forgets the size when nothing is picked, and stops asking when told', async () => {
		post.mockImplementation(() => answers(5, 1));
		const sized = new PickedSize();
		sized.ask(['a']);
		await settle();
		sized.ask([]);
		expect(sized.bytes).toBeUndefined();

		sized.ask(['b']);
		sized.stop();
		await settle();
		expect(post).toHaveBeenCalledTimes(1);
		expect(sized.bar).toEqual({ size: undefined, sizing: false });
	});
});
