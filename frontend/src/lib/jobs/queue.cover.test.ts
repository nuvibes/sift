/* The steps of a task opened out on Activity: more of them on asking, kept in step with the queue,
 * and gone with the task. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import type { Job, JobsPage, StepsPage } from './family';
import { Queue } from './queue.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

const NOTHING = { files: 0, asset_id: null, name: null };

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

interface Asked {
	query: { limit: number; offset: number };
}

/** How many steps the task has, and what a read of them throws instead. */
let steps: number;
let refusal: Error | null;
/** Every read of the steps, by where it started and how many it asked for. */
let reads: { offset: number; limit: number }[];

beforeEach(() => {
	steps = 120;
	refusal = null;
	reads = [];
	mocks.get.mockImplementation(async (path: string, { query }: Asked) => {
		if (path === '/jobs') return { jobs: [], total: 0, importing: NOTHING } as unknown as JobsPage;
		expect(path).toBe('/jobs/scan-1/steps');
		reads.push({ offset: query.offset, limit: query.limit });
		if (refusal) throw refusal;
		const count = Math.max(0, Math.min(query.limit, steps - query.offset));
		return {
			jobs: Array.from({ length: count }, (_, at) => ({ id: `step-${query.offset + at}` }) as Job),
			total: steps,
			at_least: false
		} as StepsPage;
	});
});

const shown = (queue: Queue) => queue.stepsOf('scan-1')?.jobs.map((one) => one.id);

describe('the steps of an opened task', () => {
	it('grow by a page on asking for more, the ones already shown staying first', async () => {
		const queue = new Queue();
		await queue.toggle('scan-1');
		expect(shown(queue)).toHaveLength(50);

		await queue.moreSteps('scan-1');
		expect(shown(queue)).toHaveLength(100);
		expect(shown(queue)?.[0]).toBe('step-0');
		expect(shown(queue)?.at(-1)).toBe('step-99');

		await queue.moreSteps('scan-1');
		expect(shown(queue)).toHaveLength(120);
		expect(queue.stepsOf('scan-1')?.total).toBe(120);
	});

	it('are read again with the queue, as many as were shown, and no further', async () => {
		const queue = new Queue();
		await queue.toggle('scan-1');
		await queue.moreSteps('scan-1');
		reads = [];
		steps = 300;

		await queue.refresh();

		expect(reads).toEqual([{ offset: 0, limit: 100 }]);
		expect(shown(queue)).toHaveLength(100);
		expect(queue.stepsOf('scan-1')?.total).toBe(300);
	});

	it('are not read with the queue once the task is folded again', async () => {
		const queue = new Queue();
		await queue.toggle('scan-1');
		await queue.toggle('scan-1');
		reads = [];

		await queue.refresh();

		expect(reads).toEqual([]);
	});

	it('fold away with a task that is gone', async () => {
		const queue = new Queue();
		await queue.toggle('scan-1');
		refusal = new ApiError(404, 'not found', 'That task is gone.');

		await queue.refresh();

		expect(queue.isOpen('scan-1')).toBe(false);
		expect(queue.stepsOf('scan-1')).toBeNull();
		expect(queue.problem).toBeNull();
	});

	it('stay as they are when a read of them fails for any other reason', async () => {
		const queue = new Queue();
		await queue.toggle('scan-1');
		refusal = new ApiError(500, 'server error');

		await queue.refresh();

		expect(queue.isOpen('scan-1')).toBe(true);
		expect(shown(queue)).toHaveLength(50);
	});
});
