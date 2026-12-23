/* A run said by its toasts: the one still going makes way for its end, a bell during a read is not
 * lost, and the folder a run holds back. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import {
	BenchmarkToasts,
	heldFolder,
	type BenchmarkToast,
	type FirstBenchmarkRead
} from './toasts-benchmark.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), show: vi.fn(), dismiss: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: mocks.show, dismiss: mocks.dismiss }
}));

const read = (state: string, over: Partial<FirstBenchmarkRead> = {}) =>
	({
		state,
		job_id: 'j1',
		said: `it is ${state}`,
		measured: false,
		held: null,
		...over
	}) as FirstBenchmarkRead;
const NONE = read('none', { job_id: null, said: null });

beforeEach(() => void mocks.show.mockReturnValue(7));
afterEach(() => vi.resetAllMocks());

it('takes the toast of a run still going away when the run ends', async () => {
	mocks.get
		.mockResolvedValueOnce(NONE)
		.mockResolvedValueOnce(read('running'))
		.mockResolvedValueOnce(read('set', { measured: true }));
	const listener = new BenchmarkToasts();
	await listener.look();
	await listener.look();
	expect(mocks.show.mock.calls.map(([said]) => said)).toEqual(['it is running']);
	expect(mocks.dismiss).not.toHaveBeenCalled();

	await listener.look();

	expect(mocks.dismiss.mock.calls).toEqual([[7]]);
	expect(mocks.show.mock.calls.map(([said]) => said)).toEqual(['it is running', 'it is set']);
});

it('reads once more for every bell that rang during a read', async () => {
	const lands: ((answer: FirstBenchmarkRead) => void)[] = [];
	const said: BenchmarkToast[] = [];
	const listener = new BenchmarkToasts(
		() => new Promise((land) => lands.push(land)),
		(toast) => said.push(toast)
	);
	const looking = listener.look();
	await listener.look();
	await listener.look();
	expect(lands).toHaveLength(1);

	lands[0](NONE);
	await vi.waitFor(() => expect(lands).toHaveLength(2));
	lands[1](read('running'));
	await looking;

	expect(lands).toHaveLength(2);
	expect(said.map((one) => one.message)).toEqual(['it is running']);
});

it('says which folder a run holds back only while it goes, and none where it cannot be read', async () => {
	const held = 'beach waits for the benchmark';
	mocks.get.mockResolvedValueOnce(read('waiting', { held }));
	expect(await heldFolder()).toBe(held);

	mocks.get.mockResolvedValueOnce(read('set', { held }));
	expect(await heldFolder()).toBeNull();

	mocks.get.mockRejectedValueOnce(new Error('no'));
	expect(await heldFolder()).toBeNull();
	expect(mocks.get.mock.calls).toEqual(Array(3).fill(['/performance/benchmark']));
});
