import { glanceOf, passOf, record } from '$lib/jobs/testing-records';
import { flushSync } from 'svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from '$lib/api/client';
import { signOut } from '$lib/shell/sign-out';
import { Imports, NOTHING_TO_GLANCE_AT, SETTLE_MS, imports } from './imports.svelte';
import type { components } from '$lib/api/schema';
import type { JobsPage } from '$lib/jobs/family';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

const NOTHING = { files: 0, asset_id: null, name: null };

/* What a screen is told, given what the queue answered with. */

type Row = Pick<
	components['schemas']['JobView'],
	'id' | 'parent_id' | 'type' | 'state' | 'run_after' | 'subject_id'
>;

function job(
	id: string,
	type: string,
	state: Row['state'],
	parent: string | null = null,
	subject: string | null = null
): Row {
	/* `run_after` is sent on every job (null on one that may be taken now), so a row without it
	   is a row the queue could not have answered with. */
	return { id, parent_id: parent, type, state, run_after: null, subject_id: subject };
}

function push(...jobs: Row[]) {
	imports.apply({ jobs });
}

/** One reading of the queue's few numbers: so many tasks bringing something new, so many scans. */
function glance(arriving: number, scanning = 0) {
	imports.glanceAtQueue(glanceOf({ arriving, scanning }));
}

beforeEach(() => {
	// A module singleton, so each test starts it from nothing.
	push();
	push();
	glance(0);
	imports.settled = 0;
	// The Downloads row's facts are their own read, which a push does not touch. Reset them here.
	imports.glance(NOTHING_TO_GLANCE_AT);
});

describe('the files arriving, which is what "Importing N files" says', () => {
	const importing = (
		files: number,
		asset_id: string | null = null,
		name: string | null = null
	) => ({
		files,
		asset_id,
		name
	});
	const page = (said: ReturnType<typeof importing>) =>
		({ jobs: [], working: 2, importing: said }) as unknown as JobsPage;

	it("is the server's count and its one file, whatever the page of the queue holds", () => {
		imports.hold(page(importing(1200)), imports.sent());
		expect([imports.arriving, imports.arrivingFile]).toEqual([1200, null]);
		imports.hold(page(importing(1, 'file-1', 'clip.mp4')), imports.sent());
		expect(imports.arrivingFile).toEqual({ id: 'file-1', name: 'clip.mp4' });
		imports.hold(page(importing(0)), imports.sent());
		expect([imports.arriving, imports.arrivingFile]).toEqual([0, null]);
	});

	it('takes the newest answer of every read of the queue, not the last to come back', () => {
		const [first, second] = [imports.sent(), imports.sent()];
		imports.hold(page(importing(3)), second);
		imports.hold(page(importing(60)), first);
		expect(imports.arriving).toBe(3);
		expect(imports.tasks?.importing.files).toBe(3);
	});

	it('follows every beat of the feed, and ends with the import, asking nothing', async () => {
		/* The page of tasks is read once in ten seconds: a line counted from it stood at 60 files
		   for three seconds after the import was over, and missed one small file altogether. */
		vi.useFakeTimers();
		const get = vi.spyOn(api, 'get').mockResolvedValue(undefined as never);
		const mine = new Imports();
		const seen: number[] = [];
		for (const files of [60, 31, 1, 0]) {
			mine.told(glanceOf({ importing: importing(files) }));
			mine.heardJobs();
			seen.push(mine.arriving);
			await vi.advanceTimersByTimeAsync(1000);
		}
		expect(seen).toEqual([60, 31, 1, 0]);
		await vi.advanceTimersByTimeAsync(30_000);
		expect(get).not.toHaveBeenCalled();
		mine.stop();
		get.mockRestore();
		vi.useRealTimers();
	});

	it('asks for the count at a bell that brought none, at most once a second', async () => {
		vi.useFakeTimers();
		const get = vi
			.spyOn(api, 'get')
			.mockResolvedValue(glanceOf({ importing: importing(7) }) as never);
		const mine = new Imports();
		for (let ring = 0; ring < 12; ring += 1) {
			mine.heardJobs();
			await vi.advanceTimersByTimeAsync(250);
		}
		expect(mine.arriving).toBe(7);
		const asked = get.mock.calls.map(([path]) => path);
		expect(new Set(asked)).toEqual(new Set(['/jobs/glance']));
		expect(asked.length).toBeLessThanOrEqual(4);
		mine.stop();
		get.mockRestore();
		vi.useRealTimers();
	});

	it('keeps what the feed said over an answer asked for before it', async () => {
		let answer: (said: unknown) => void = () => undefined;
		const get = vi
			.spyOn(api, 'get')
			.mockImplementation(() => new Promise((resolve) => (answer = resolve as never)));
		const mine = new Imports();
		const out = mine.look();
		mine.told(glanceOf({ importing: importing(3), working: 3 }));
		answer(glanceOf({ importing: importing(60), working: 60 }));
		await out;
		expect([mine.arriving, mine.working]).toEqual([3, 3]);
		get.mockRestore();
	});
});

describe('downloads, counted apart for their own indicator', () => {
	it('turns for what the rows say is fetching or will start, and nothing else', () => {
		imports.glance({ ...NOTHING_TO_GLANCE_AT, downloading: 2 });
		expect(imports.downloading).toBe(2);
	});

	/* The queue's page is the newest fifty jobs of every kind, so a download can scroll off it
	   behind a few seconds of background work while it still waits. */
	it('is not moved by a page of the work queue', () => {
		imports.glance({ ...NOTHING_TO_GLANCE_AT, downloading: 1 });
		push(job('a', 'download', 'running'), job('b', 'download', 'queued'));
		expect(imports.downloading).toBe(1);
		push();
		expect(imports.downloading, 'nor by a page with no download on it').toBe(1);
	});

	it('is asked for again when a download task moves, and by no other work', async () => {
		const get = vi.spyOn(api, 'get').mockResolvedValue(NOTHING_TO_GLANCE_AT as never);
		const mine = new Imports();
		const said = (working: number, download: Record<string, number>) =>
			mine.told(glanceOf({ working, followed: { download } }));
		said(9, { done: 2 });
		said(8, { done: 2 });
		expect(get).not.toHaveBeenCalled();
		said(8, { done: 2, blocked: 1 });
		expect(get.mock.calls.map(([path]) => path)).toEqual(['/downloads/glance']);
		mine.stop();
		get.mockRestore();
	});
});

describe('how many Sites are asking for cookies', () => {
	/* The rail's Downloads item wears this, in the warning colour, beside the spinner, and it is
	   the same number the Downloads screen's Edit cookies row wears. */
	it('counts a download stopped waiting for cookies', () => {
		imports.glance({ ...NOTHING_TO_GLANCE_AT, waiting_for_cookies: 1 });
		expect(imports.waitingForCookies).toBe(1);
		expect(imports.downloading, 'a blocked download is not fetching').toBe(0);
	});

	it('adds the Sites whose saved cookies have run out', () => {
		imports.glance({ ...NOTHING_TO_GLANCE_AT, waiting_for_cookies: 1 });
		imports.expiredCookies = 2;
		expect(imports.cookiesWanted).toBe(3);
		imports.expiredCookies = 0;
	});
});

describe('the Downloads status light', () => {
	it('is nothing until a download has ended unseen', () => {
		imports.glance({ ...NOTHING_TO_GLANCE_AT, downloading: 1 });
		expect(imports.downloadStatus, 'a running download lights no dot').toBe('none');
	});

	it('goes green for one that landed and red for one that failed, and red outranks green', () => {
		imports.glance({ ...NOTHING_TO_GLANCE_AT, landed_unseen: 1 });
		expect(imports.downloadStatus).toBe('success');
		imports.glance({ ...NOTHING_TO_GLANCE_AT, landed_unseen: 1, failed_unseen: 1 });
		expect(imports.downloadStatus).toBe('error');
	});

	it('is not lit or put out by a page of the work queue', () => {
		imports.glance({ ...NOTHING_TO_GLANCE_AT, failed_unseen: 1 });
		push(job('a', 'download', 'done'));
		push();
		expect(imports.downloadStatus).toBe('error');
	});

	/* Marked on the rows, so the dot is out in every window and a reload does not bring it back:
	   a memory held in one window would come back on every restart, or never light at all. */
	it('goes out immediately when seen, and the rows are told', async () => {
		const post = vi.spyOn(api, 'post').mockResolvedValue(undefined);
		imports.glance({ ...NOTHING_TO_GLANCE_AT, landed_unseen: 2, failed_unseen: 1 });

		imports.clearDownloadStatus();

		expect(imports.downloadStatus).toBe('none');
		expect(post).toHaveBeenCalledWith('/downloads/seen', {});
		post.mockRestore();
	});
});

describe('telling a screen to re-ask', () => {
	it('says so when work finishes, because that is when there is something new to show', () => {
		glance(2);
		expect(imports.settled).toBe(0);

		glance(0);

		expect(imports.settled).toBe(1);
	});

	it('stays quiet while work is only being taken on', () => {
		/* A file being accepted is not a file that can be drawn. */
		glance(1);
		glance(2);

		expect(imports.settled).toBe(0);
	});

	it('re-asks when a scan finishes, since a re-added folder links files with no arriving work', () => {
		/* Adding a folder Sift already knows links its files back into view but enqueues no
		 * probe, so without this the grid would never hear the catalog had changed and the files
		 * would stay off it until a reload. */
		imports.settled = 0;

		glance(0, 1);
		expect(imports.settled, 'a scan merely starting is not a reason to re-ask').toBe(0);

		glance(0, 0);
		expect(imports.settled, 'a scan finishing did not re-ask the grid').toBe(1);
	});
});

describe('whether one file is done with', () => {
	it('is false for a job nobody has seen yet, not true', () => {
		/* The important one. This is asked the instant a file is accepted (before the queue's
		 * next push carries it), and "not currently in flight" is indistinguishable from
		 * "already finished" at that moment. */
		expect(imports.landed('never-seen')).toBe(false);
	});

	it('is false while the job itself is still going', () => {
		push(job('import-1', 'import', 'running'));

		expect(imports.landed('import-1')).toBe(false);
	});

	it('is TRUE once the import is done, even though its thumbnail is not', () => {
		/* The library row exists as soon as the import finishes, so the grid already draws a
		 * real tile for the file, shimmering, because it has no picture yet. */
		push(job('import-1', 'import', 'done'), job('thumb-1', 'thumbnail', 'running', 'import-1'));

		expect(imports.landed('import-1')).toBe(true);
	});

	it('is true down a chain too: the descendants are not this job', () => {
		push(
			job('import-1', 'import', 'done'),
			job('probe-1', 'probe', 'done', 'import-1'),
			job('thumb-1', 'thumbnail', 'running', 'probe-1')
		);

		expect(imports.landed('import-1')).toBe(true);
	});

	it('is not confused by other work running at the same time', () => {
		push(
			job('import-1', 'import', 'done'),
			job('import-2', 'import', 'running'),
			job('thumb-2', 'thumbnail', 'queued', 'import-2')
		);

		expect(imports.landed('import-1')).toBe(true);
		expect(imports.landed('import-2')).toBe(false);
	});
});

describe('a read started from an effect', () => {
	it('is not started again by what the read itself writes', async () => {
		const get = vi
			.spyOn(api, 'get')
			.mockImplementation((path: string) =>
				Promise.resolve(
					(path === '/downloads/glance'
						? { ...NOTHING_TO_GLANCE_AT, waiting_for_cookies: 1 }
						: { sites: [] }) as never
				)
			);
		const store = new Imports();
		const end = $effect.root(() => {
			$effect(() => {
				void store.readDownloads();
				return () => store.stop();
			});
		});
		try {
			for (let turn = 0; turn < 20; turn += 1) await Promise.resolve();
			flushSync();
			for (let turn = 0; turn < 20; turn += 1) await Promise.resolve();
			const glances = get.mock.calls.filter(([path]) => path === '/downloads/glance');
			expect(glances, 'one waiting Site made the page read without stopping').toHaveLength(1);
		} finally {
			end();
			get.mockRestore();
		}
	});
});

describe('the read after the queue goes quiet', () => {
	const family = (queued: number, on_request: number) =>
		passOf(
			'Generate',
			record({ state: queued ? 'due' : 'idle', waiting: queued, left: { queued, on_request } })
		) as never;
	const page = (families: Record<string, never>) =>
		({ jobs: [], families, importing: NOTHING }) as never;

	it('reads once more, past both caches, when a pass shows work waiting and nothing outstanding', async () => {
		vi.useFakeTimers();
		try {
			const get = vi.spyOn(api, 'get').mockResolvedValue(page({ generate: family(0, 2) }));
			const store = new Imports();
			await store.refresh();
			expect(get).toHaveBeenCalledTimes(1);
			await vi.advanceTimersByTimeAsync(SETTLE_MS);
			expect(
				get,
				'the queue went quiet with a count that could be stale, and nothing re-read'
			).toHaveBeenCalledTimes(2);
			await vi.advanceTimersByTimeAsync(SETTLE_MS * 3);
			expect(get, 'the settling read went on re-reading an idle library').toHaveBeenCalledTimes(2);
		} finally {
			vi.restoreAllMocks();
			vi.useRealTimers();
		}
	});

	/* Sign out with the settling read still due: the login page must not draw a refused GET /jobs. */
	it('asks the queue nothing after signing out, not even the read it had due', async () => {
		vi.useFakeTimers();
		try {
			const get = vi.spyOn(api, 'get').mockResolvedValue(page({ generate: family(0, 2) }));
			vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
			await imports.refresh();
			get.mockClear();
			await signOut();
			await vi.advanceTimersByTimeAsync(SETTLE_MS * 3);
			expect(get.mock.calls.map(([path]) => path)).toEqual([]);
		} finally {
			vi.restoreAllMocks();
			vi.useRealTimers();
		}
	});

	it('drops a refusal that lands after the session ended, so the next account still reads', async () => {
		let answer: (error: unknown) => void = () => undefined;
		const get = vi
			.spyOn(api, 'get')
			.mockImplementationOnce(() => new Promise((_, refuse) => (answer = refuse)));
		try {
			const out = imports.refresh();
			imports.stop();
			answer(new ApiError(401, 'Not signed in'));
			await out;
			get.mockResolvedValue(page({}));
			await imports.refresh();
			expect(get).toHaveBeenCalledTimes(2);
			expect(imports.live).toBe(true);
		} finally {
			vi.restoreAllMocks();
		}
	});

	it('reads nothing more while work is outstanding, or when nothing is waiting', async () => {
		vi.useFakeTimers();
		try {
			const get = vi.spyOn(api, 'get').mockResolvedValue(page({ generate: family(3, 2) }));
			const store = new Imports();
			await store.refresh();
			get.mockResolvedValue(page({ generate: family(0, 0) }));
			await store.refresh();
			await vi.advanceTimersByTimeAsync(SETTLE_MS * 2);
			expect(get, 'a running or finished library was re-read on a timer').toHaveBeenCalledTimes(2);
		} finally {
			vi.restoreAllMocks();
			vi.useRealTimers();
		}
	});
});

describe('a busy queue', () => {
	it('asks one question at a time, and once more for everybody who asked meanwhile', async () => {
		const answers: Array<(page: never) => void> = [];
		const get = vi
			.spyOn(api, 'get')
			.mockImplementation(() => new Promise((resolve) => answers.push(resolve as never)));
		try {
			const store = new Imports();
			const asks = [store.refresh(), store.refresh(), store.refresh()];
			await vi.waitFor(() => expect(answers).toHaveLength(1));
			expect(
				get,
				'the bell rang three times and three reads went out side by side'
			).toHaveBeenCalledTimes(1);

			answers[0]({ jobs: [job('a', 'import', 'running')], importing: NOTHING } as never);
			await vi.waitFor(() => expect(answers).toHaveLength(2));
			expect(store.page?.jobs).toHaveLength(1);
			answers[1]({ jobs: [], importing: NOTHING } as never);
			await Promise.all(asks);

			expect(get).toHaveBeenCalledTimes(2);
			expect(store.page?.jobs).toHaveLength(0);
		} finally {
			vi.restoreAllMocks();
		}
	});

	it('owes nothing to a session that ended while a read was out', async () => {
		let answer: (page: never) => void = () => undefined;
		const get = vi
			.spyOn(api, 'get')
			.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve as never)));
		try {
			const store = new Imports();
			const out = store.refresh();
			void store.refresh();
			store.stop();
			answer({ jobs: [] } as never);
			await out;
			expect(get).toHaveBeenCalledTimes(1);
		} finally {
			vi.restoreAllMocks();
		}
	});
});

describe("the feed's bells while an import rings them every second", () => {
	it('read the tasks once in each ten seconds while a screen draws them, and the Downloads row', async () => {
		vi.useFakeTimers();
		try {
			const get = vi
				.spyOn(api, 'get')
				.mockImplementation(async (path: string) =>
					path === '/downloads/glance'
						? NOTHING_TO_GLANCE_AT
						: ({ jobs: [], importing: NOTHING } as never)
				);
			const store = new Imports();
			const drawing = store.drawsTasks();
			for (let second = 0; second < 60; second += 1) {
				store.told(glanceOf());
				store.heardJobs();
				store.heardDownloads();
				await vi.advanceTimersByTimeAsync(1000);
			}
			const asked = (path: string) => get.mock.calls.filter(([one]) => one === path).length;
			expect(asked('/jobs')).toBeGreaterThanOrEqual(6);
			expect(asked('/jobs'), 'the queue was read for every bell').toBeLessThanOrEqual(7);
			expect(asked('/downloads/glance')).toBeGreaterThanOrEqual(6);
			expect(asked('/downloads/glance'), 'the row was read for every bell').toBeLessThanOrEqual(7);

			drawing.done();
			drawing.done();
			get.mockClear();
			for (let second = 0; second < 60; second += 1) {
				store.told(glanceOf());
				store.heardJobs();
				await vi.advanceTimersByTimeAsync(1000);
			}
			expect(get, 'the tasks were read with no screen drawing them').not.toHaveBeenCalled();
		} finally {
			vi.restoreAllMocks();
			vi.useRealTimers();
		}
	});

	it('drop the read owed at the end of the window when the session ends', async () => {
		vi.useFakeTimers();
		try {
			const get = vi.spyOn(api, 'get').mockResolvedValue({ jobs: [] } as never);
			const store = new Imports();
			store.drawsTasks();
			store.heardJobs();
			await vi.advanceTimersByTimeAsync(1000);
			store.heardJobs();
			store.stop();
			get.mockClear();
			await vi.advanceTimersByTimeAsync(SETTLE_MS * 3);
			expect(get).not.toHaveBeenCalled();
		} finally {
			vi.restoreAllMocks();
			vi.useRealTimers();
		}
	});
});
