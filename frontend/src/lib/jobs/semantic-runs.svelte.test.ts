/* The two long-running things searching by meaning does, followed from outside any one screen. */

import type { TaskRecord } from './standing';
import { noEnd, passOf, range, record } from './testing-records';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { settingChanges } from '$lib/library/changes.svelte';
import type { SemanticStatus } from '$lib/search/semantic.svelte';

const semanticStatus = vi.hoisted(() => vi.fn());
const semanticAvailable = vi.hoisted(() => vi.fn());
const semanticCoverage = vi.hoisted(() => vi.fn());
const apiGet = vi.hoisted(() => vi.fn());
const activity = vi.hoisted(() => ({ page: null as unknown }));

vi.mock('$lib/api/client', () => ({
	api: { get: apiGet },
	ApiError: class extends Error {}
}));

vi.mock('$lib/search/semantic.svelte', () => ({
	FETCHING_MODELS: 'semantic_fetch_models',
	semanticStatus,
	semanticAvailable,
	semanticCoverage
}));

vi.mock('$lib/jobs/queue.svelte', () => ({
	isFinished: (state: string) => ['done', 'failed', 'canceled'].includes(state),
	/* Activity's rows, as the test sets them. */
	Queue: class {
		get page() {
			return activity.page;
		}
		refresh() {
			return Promise.resolve();
		}
	}
}));

const { availability, coverage, describing, modelFetch } =
	await import('$lib/jobs/semantic-runs.svelte');

/** A status with everything answered, so a test only says the part it is about. */
function status(overrides: Partial<SemanticStatus> = {}): SemanticStatus {
	return {
		supported: true,
		enabled: true,
		ready: true,
		family: 'compact',
		device: 'cpu',
		indexed_frames: 0,
		described_files: 0,
		counted: true,
		device_checking: false,
		waiting_files: 0,
		unread_files: 0,
		running_jobs: 0,
		described_by_another_model: 0,
		problem: null,
		why: null,
		installed: [],
		switch: null,
		...overrides
	};
}

/* Start reading, and let the first reading land. */
async function attach() {
	void describing.attach();
	await vi.advanceTimersByTimeAsync(0);
}

beforeEach(() => {
	vi.useFakeTimers();
	semanticStatus.mockReset();
	semanticAvailable.mockReset();
	semanticCoverage.mockReset();
	apiGet.mockReset();
});

afterEach(() => {
	describing.detach();
	describing.status = null;
	describing.outcome = null;
	modelFetch.couldNotStart('');
	modelFetch.outcome = null;
	vi.useRealTimers();
});

/* --- describing the library ------------------------------------------------------------- */

describe('whether anything is actually describing', () => {
	it('says nothing is running before the first reading lands', () => {
		expect(describing.running).toBe(false);
		expect(describing.stopped).toBe(false);
	});

	it('follows the queue rather than the count of files left', async () => {
		describing.status = status({ described_files: 10, waiting_files: 90, running_jobs: 3 });

		expect(describing.running).toBe(true);
		expect(describing.stopped).toBe(false);
	});

	it('a run that stopped halfway is stopped, not running', async () => {
		/* The exact state switching the feature off mid-run leaves behind: work left, nothing
		   doing it. */
		describing.status = status({ described_files: 10, waiting_files: 90, running_jobs: 0 });

		expect(describing.running).toBe(false);
		expect(describing.stopped).toBe(true);
	});

	it('a library with nothing left is neither running nor stopped', () => {
		describing.status = status({ described_files: 100, waiting_files: 0, running_jobs: 0 });

		expect(describing.running).toBe(false);
		expect(describing.stopped).toBe(false);
	});

	it('a feature that cannot run is neither, whatever the counts say', () => {
		/* Switched on with no models is an ordinary state. */
		describing.status = status({ ready: false, waiting_files: 90, running_jobs: 0 });

		expect(describing.running).toBe(false);
		expect(describing.stopped).toBe(false);
	});
});

describe('how far through it is', () => {
	it('is null on an install where nothing has been described and nothing is waiting', () => {
		/* Not "0% done": not started. A bar at zero on a fresh install reads as stuck. */
		describing.status = status();

		expect(describing.fraction).toBeNull();
	});

	it('is the share of the whole once there is something to divide by', () => {
		describing.status = status({ described_files: 25, waiting_files: 75 });

		expect(describing.fraction).toBeCloseTo(0.25);
	});
});

describe('reading a run while it goes', () => {
	it('picks up a run already going, so opening the pane joins it', async () => {
		semanticStatus.mockResolvedValue(
			status({ described_files: 5, waiting_files: 5, running_jobs: 2 })
		);

		await attach();

		expect(describing.done).toBe(5);
		expect(describing.left).toBe(5);
		expect(describing.running).toBe(true);
	});

	it('reads the queue afresh once a Build has been asked for here', async () => {
		semanticStatus.mockResolvedValue(status({ waiting_files: 5, running_jobs: 1 }));
		describing.follow();
		await vi.advanceTimersByTimeAsync(2100);

		expect(describing.running).toBe(true);
	});

	it('stops and says so when the switch goes off underneath it', async () => {
		semanticStatus.mockResolvedValue(status({ ready: false, waiting_files: 40 }));
		describing.follow();
		await vi.advanceTimersByTimeAsync(2100);

		expect(describing.running).toBe(false);
		expect(describing.outcome).toMatch(/Sift keeps the ones that are already done/);
	});

	it('says nothing stopped on opening a pane whose models are missing', async () => {
		semanticStatus.mockResolvedValue(status({ ready: false, waiting_files: 40 }));

		await attach();

		expect(describing.outcome).toBeNull();
	});

	it('says it stopped when a run it joined goes off underneath it', async () => {
		semanticStatus
			.mockResolvedValueOnce(status({ waiting_files: 5, running_jobs: 2 }))
			.mockResolvedValue(status({ ready: false, waiting_files: 5 }));

		await attach();
		await vi.advanceTimersByTimeAsync(2100);

		expect(describing.outcome).toMatch(/Sift keeps the ones that are already done/);
	});

	it('says how many were left when a run stops with work outstanding', async () => {
		semanticStatus.mockResolvedValue(status({ described_files: 3, waiting_files: 17 }));

		await attach();

		expect(describing.outcome).toContain('17');
		expect(describing.outcome).toMatch(/To continue, use Run now on Identify in Import tasks/);
	});

	it('says everything is described when there is nothing left and something was done', async () => {
		semanticStatus.mockResolvedValue(status({ described_files: 12, waiting_files: 0 }));

		await attach();

		expect(describing.outcome).toMatch(/Sift processed every file it can open for Smart Search/i);
	});

	it('says nothing at all on an install where nothing has ever been described', async () => {
		semanticStatus.mockResolvedValue(status());

		await attach();

		expect(describing.outcome).toBeNull();
	});

	it('a reading that cannot be taken ends the watch rather than clearing the screen', async () => {
		semanticStatus.mockRejectedValue(new Error('offline'));

		await attach();

		expect(describing.status).toBeNull();
	});

	it('a reading that fails while files are described is asked for again', async () => {
		semanticStatus
			.mockResolvedValueOnce(status({ described_files: 5, waiting_files: 5, running_jobs: 2 }))
			.mockRejectedValueOnce(new Error('offline'))
			.mockResolvedValue(status({ described_files: 10 }));

		await attach();
		await vi.advanceTimersByTimeAsync(4100);

		expect(describing.running).toBe(false);
		expect(describing.outcome).toMatch(/Sift processed every file it can open for Smart Search/i);
	});

	it('stops reading once the pane goes', async () => {
		semanticStatus.mockResolvedValue(status({ waiting_files: 5, running_jobs: 1 }));
		await attach();
		const readings = semanticStatus.mock.calls.length;

		describing.detach();
		await vi.advanceTimersByTimeAsync(6000);

		expect(semanticStatus.mock.calls.length).toBe(readings);
	});
});

describe('how long is left', () => {
	/* One figure on every screen: Activity's Time left for meaning, never a rate of its own. */
	const family = (ends: TaskRecord['ends']) => ({
		families: { semantic: passOf('Smart Search', record({ state: 'working', ends })) }
	});

	it('says Calculating before Activity has a row to read', async () => {
		activity.page = null;
		semanticStatus.mockResolvedValue(
			status({ described_files: 0, waiting_files: 100, running_jobs: 1 })
		);
		await attach();

		expect(describing.timeLeft).toBe('Calculating: waiting for the first files to finish');
	});

	it("says Activity's range for meaning, whatever the count did lately", async () => {
		activity.page = family(range(600, 900));
		let left = 100;
		semanticStatus.mockImplementation(async () =>
			status({ described_files: 200 - left, waiting_files: left, running_jobs: 1 })
		);
		await attach();
		for (let tick = 0; tick < 8; tick += 1) {
			left -= 10;
			await vi.advanceTimersByTimeAsync(2100);
		}

		expect(describing.timeLeft).toBe('about 10 to 15 minutes');
	});

	it("says the row's own words while Activity's row has stopped", async () => {
		activity.page = family(noEnd('stalled'));
		semanticStatus.mockResolvedValue(
			status({ described_files: 5, waiting_files: 95, running_jobs: 1 })
		);
		await attach();

		expect(describing.timeLeft).toBe('Waiting for other tasks');
	});
});

/* --- fetching the models ---------------------------------------------------------------- */

/* The progress of a download is read off the jobs list, which is one `api.get`. */
function theJobSays(row: {
	state: string;
	progress?: number;
	note?: string | null;
	error?: string | null;
}): void {
	apiGet.mockResolvedValue({ jobs: [{ id: 'job-1', progress: 0, note: null, ...row }] });
}

describe('following a model download', () => {
	it('is not running until one is', () => {
		expect(modelFetch.running).toBe(false);
	});

	it('carries the job note, which is what says which file of the set this is', async () => {
		theJobSays({ state: 'running', progress: 0.4, note: '2 of 3 - word reader' });
		modelFetch.follow('job-1');
		await vi.advanceTimersByTimeAsync(2100);

		expect(modelFetch.fraction).toBeCloseTo(0.4);
		expect(modelFetch.note).toBe('2 of 3 - word reader');
	});

	it('re-reads whether the install can search by meaning once the job is over', async () => {
		/* Deliberately re-read rather than deduced from the job's last state: finishing, failing
		   and being cancelled all ask the same question, and the status is where it is answered. */
		apiGet.mockResolvedValue({ jobs: [] });
		semanticStatus.mockResolvedValue(status({ ready: true }));
		semanticAvailable.mockResolvedValue({ available: true, why: null });
		modelFetch.follow('job-1');
		await vi.advanceTimersByTimeAsync(2100);

		expect(modelFetch.running).toBe(false);
		expect(modelFetch.outcome).toMatch(/you can use Smart Search now/i);
		expect(availability.why).toBeNull();
	});

	it("says a failed download's own reason, not that anything arrived", async () => {
		theJobSays({ state: 'failed', progress: 0, error: 'WeightError: The reader model failed.' });
		semanticStatus.mockResolvedValue(status({ ready: false }));
		semanticAvailable.mockResolvedValue({ available: false, why: 'no_models' });
		modelFetch.follow('job-1');
		await vi.advanceTimersByTimeAsync(2100);

		expect(modelFetch.outcome).toBe('The reader model failed.');
	});

	it('says so when the run can no longer be followed at all', async () => {
		apiGet.mockRejectedValue(new Error('offline'));
		modelFetch.follow('job-1');
		await vi.advanceTimersByTimeAsync(2100);

		expect(modelFetch.running).toBe(false);
		expect(modelFetch.outcome).toMatch(/open activity/i);
	});

	it('picks up a download already going when a screen opens', async () => {
		apiGet.mockResolvedValue({
			jobs: [
				{ id: 'old', state: 'done' },
				{ id: 'live', state: 'running' }
			]
		});

		await modelFetch.resume();

		expect(modelFetch.running).toBe(true);
	});

	it('joins one already being followed rather than starting a second watcher', async () => {
		theJobSays({ state: 'running', progress: 0.1 });
		apiGet.mockClear();
		modelFetch.follow('job-1');

		await modelFetch.resume();

		expect(apiGet).not.toHaveBeenCalled();
	});

	it('follows nothing when every download is over', async () => {
		apiGet.mockResolvedValue({ jobs: [{ id: 'old', state: 'done' }] });

		await modelFetch.resume();

		expect(modelFetch.running).toBe(false);
	});

	it('a failure to start is said rather than shown as a run', () => {
		modelFetch.couldNotStart('The models could not be fetched.');

		expect(modelFetch.running).toBe(false);
		expect(modelFetch.outcome).toBe('The models could not be fetched.');
	});
});

/* --- whether Smart Search can be used, and why not --------------------------------------- */

describe('whether Smart Search can be used', () => {
	it('reads the answer again on demand, which is what a switch elsewhere does', async () => {
		semanticAvailable.mockResolvedValue({ available: true, why: null });
		await availability.refresh();
		expect(availability.why).toBeNull();

		semanticAvailable.mockResolvedValue({ available: false, why: 'off' });
		await availability.refresh();
		expect(availability.why).toBe('off');
	});

	it('says there was no answer rather than keeping the last one', async () => {
		semanticAvailable.mockResolvedValue({ available: true, why: null });
		await availability.refresh();

		semanticAvailable.mockRejectedValue(new Error('offline'));
		await availability.refresh();

		expect(availability.why).toBe('no_answer');
	});

	it('keeps the newest answer when an older ask lands last', async () => {
		let late: (answer: unknown) => void = () => undefined;
		semanticAvailable.mockReturnValueOnce(new Promise((answer) => (late = answer)));
		const older = availability.refresh();
		semanticAvailable.mockResolvedValue({ available: true, why: null });
		await availability.refresh();

		late({ available: false, why: 'off' });
		await older;

		expect(availability.why).toBeNull();
	});

	it('asks once per page load, then again when a setting moves elsewhere', async () => {
		semanticAvailable.mockResolvedValue({ available: true, why: null });

		await availability.load();
		await availability.load();
		await availability.load();
		expect(semanticAvailable).toHaveBeenCalledTimes(1);

		semanticAvailable.mockResolvedValue({ available: false, why: 'off' });
		settingChanges.changed();
		await vi.advanceTimersByTimeAsync(0);
		expect(availability.why).toBe('off');
	});

	it('is asked again on the next use only where it said no', async () => {
		semanticAvailable.mockResolvedValue({ available: true, why: null });
		await availability.refresh();
		semanticAvailable.mockClear();
		availability.recheck();
		expect(semanticAvailable).not.toHaveBeenCalled();

		semanticAvailable.mockResolvedValue({ available: false, why: 'no_models' });
		await availability.refresh();
		semanticAvailable.mockClear();
		availability.recheck();
		expect(semanticAvailable).toHaveBeenCalledTimes(1);
	});
});

describe('how much of the library a search by meaning can reach', () => {
	it('keeps both counts, so the sentence can say one out of the other', async () => {
		semanticCoverage.mockResolvedValue({ described: 17581, library: 101397 });

		await coverage.load();

		expect(coverage.described).toBe(17581);
		expect(coverage.library).toBe(101397);
	});

	it('says nothing at all rather than a fraction it could not read', async () => {
		/* Zero and zero is how the line disappears. A sentence built out of a failed read would
		   be a number somebody could act on that nothing stands behind. */
		semanticCoverage.mockResolvedValue({ described: 17581, library: 101397 });
		await coverage.load();

		semanticCoverage.mockRejectedValue(new Error('401'));
		await coverage.load();

		expect(coverage.described).toBe(0);
		expect(coverage.library).toBe(0);
	});

	it('shares one request between walls asking at the same moment', async () => {
		/* Two walls drawing the same search must not be two counts over the library. */
		semanticCoverage.mockResolvedValue({ described: 1, library: 2 });

		await Promise.all([coverage.load(), coverage.load(), coverage.load()]);

		expect(semanticCoverage).toHaveBeenCalledTimes(1);
	});
});
