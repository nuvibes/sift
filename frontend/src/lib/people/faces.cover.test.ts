/* A scan of the whole library, followed to its end: what is left, what it could not read, and
 * what is said once it is over. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { components } from '$lib/api/schema';
import { api } from '$lib/api/client';
import { wordsOf, type ToastWords } from '$lib/components/common/toast-pieces';
import { stopScanning, sweep } from './faces.svelte';

const TICK = 2000;

type Page = Pick<
	components['schemas']['JobView'],
	'id' | 'state' | 'created_at' | 'note' | 'parent_id'
>;

const page = (id: string, at: number, more: Partial<Page> = {}): Page => ({
	id,
	state: 'done',
	created_at: at,
	note: null,
	parent_id: null,
	...more
});

const REASON = 'The drive was unplugged.';

/** The queue as the server holds it, each part of it refusable. */
let pages: Page[] = [];
let queued: () => number;
let running: () => number;
let scanned: (parent: unknown) => number;
let failed: { id: string; subject: string | null; subject_id: string | null; error: string }[] = [];
let said: string[] = [];

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');

const refused = (): never => {
	throw new Error('no answer');
};

beforeEach(() => {
	vi.useFakeTimers();
	pages = [page('p1', 100)];
	queued = () => 0;
	running = () => 0;
	scanned = () => 0;
	failed = [];
	said = [];
	post.mockReset().mockResolvedValue({});
	get.mockReset().mockImplementation(async (path, options) => {
		if (path === '/faces/settings') return { enabled: true };
		const query = (options?.query ?? {}) as Record<string, unknown>;
		if (query.type === 'face_sweep') return { jobs: pages, total: pages.length };
		if (query.type !== 'face_scan') return { jobs: [], total: 0 };
		if (query.state === 'queued') return { jobs: [], total: queued() };
		if (query.state === 'running') return { jobs: [], total: running() };
		if (query.state === 'failed') {
			const mine = query.parent_id === 'p1' ? failed : [];
			return { jobs: mine.slice(0, Number(query.limit)), total: mine.length };
		}
		return { jobs: [], total: scanned(query.parent_id) };
	});
	sweep.announceWith((words: ToastWords) => said.push(wordsOf(words)));
});

afterEach(() => {
	sweep.stopped();
	vi.useRealTimers();
});

/** Follows the run from its first page and lets this many readings of it land. */
async function follow(readings = 1): Promise<void> {
	sweep.follow('p1');
	await vi.advanceTimersByTimeAsync(TICK * readings);
}

describe('how far a scan has got', () => {
	it('is nothing until its files are counted, then what has left the queue', async () => {
		pages = [page('p1', 100, { state: 'running' })];
		queued = () => 4;
		scanned = () => 10;
		await follow();
		expect(sweep.queueing).toBe(true);
		expect(sweep.total).toBeNull();
		expect(sweep.done).toBe(0);

		pages = [page('p1', 100)];
		running = () => 1;
		await vi.advanceTimersByTimeAsync(TICK);
		expect(sweep.total).toBe(10);
		expect(sweep.left).toBe(5);
		expect(sweep.done).toBe(5);
		expect(sweep.scanned).toBe(5);
	});

	it('does not count a file it could not read as one looked at', async () => {
		scanned = () => 10;
		queued = () => 4;
		failed = ['f1', 'f2'].map((id) => ({ id, subject: null, subject_id: null, error: REASON }));
		await follow();
		expect(sweep.done).toBe(6);
		expect(sweep.scanned).toBe(4);
		expect(sweep.failed).toBe(2);
	});

	it('is never less than nothing while more waits than this run queued', async () => {
		scanned = () => 3;
		queued = () => 50;
		await follow();
		expect(sweep.done).toBe(0);
		expect(sweep.scanned).toBe(0);
	});

	it('counts the pages that answered when one does not', async () => {
		pages = [page('p2', 200, { parent_id: 'p1' }), page('p1', 100)];
		queued = () => 1;
		scanned = (parent) => (parent === 'p2' ? refused() : 7);
		await follow();
		expect(sweep.total).toBe(7);
	});

	it('goes on while files wait, though those being looked at cannot be counted', async () => {
		scanned = () => 10;
		queued = () => 4;
		running = refused;
		await follow();
		expect(sweep.left).toBe(4);
		expect(sweep.jobId).toBe('p1');
		expect(said).toEqual([]);
	});
});

describe('the end of a scan', () => {
	it("is said in the last page's own words when nothing needed a look", async () => {
		pages = [
			page('p1', 100, { note: 'the first page' }),
			page('p3', 300, { note: 'Every file was already looked at.', parent_id: 'p2' }),
			page('p2', 200, { note: 'the second page', parent_id: 'p1' })
		];
		await follow();
		expect(said).toEqual(['Every file was already looked at.']);
		expect(sweep.jobId).toBeNull();
	});

	it('counts the files it could not read, and why, where none may be named', async () => {
		scanned = () => 5;
		failed = ['f1', 'f2'].map((id) => ({
			id,
			subject: null,
			subject_id: null,
			error: `DeviceGone: ${REASON}`
		}));
		await follow();
		expect(said).toEqual([`Sift couldn't open 2 files. ${REASON}`]);
	});

	it('is not claimed when the run can no longer be read', async () => {
		await follow(0);
		get.mockRejectedValue(new Error('no answer'));
		await vi.advanceTimersByTimeAsync(TICK * 3);
		expect(sweep.jobId).toBeNull();
		expect(said).toEqual([]);
		expect(get, 'it went on asking').toHaveBeenCalledTimes(1);
	});
});

describe('stopping a scan', () => {
	it('cancels the run and stops following it at once', async () => {
		queued = () => 4;
		await follow();
		get.mockClear();
		await stopScanning('p1');
		expect(post).toHaveBeenCalledExactlyOnceWith('/jobs/p1/cancel');
		expect(sweep.jobId).toBeNull();
		expect(sweep.queueing).toBe(false);

		await vi.advanceTimersByTimeAsync(TICK * 3);
		expect(get).not.toHaveBeenCalled();
		expect(said, 'a stopped scan said it had finished').toEqual([]);
	});

	it('goes on being followed when the server refuses to stop it', async () => {
		queued = () => 4;
		await follow();
		post.mockRejectedValue(new Error('refused'));
		await expect(stopScanning('p1')).rejects.toThrow('refused');
		expect(sweep.jobId).toBe('p1');
	});
});
