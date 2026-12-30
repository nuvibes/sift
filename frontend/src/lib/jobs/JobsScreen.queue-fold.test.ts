/* The Task Queue folded on the Tasks tab: shut until opened, remembered per browser, opened by
 * whatever points into it, and never hiding that a task failed. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { asTheFeed, jobChanges, jobEnds } from '$lib/library/changes.svelte';
import { imports } from '$lib/library/imports.svelte';
import { drilldown } from '$lib/settings-ui/drilldown.svelte';
import type { Job, JobsPage } from './family';
import JobsScreen from './JobsScreen.svelte';

const KEPT = 'sift.tasks.fold.queue';

function job(id: string, state: Job['state']): Job {
	return {
		...{ id, state, name: `file-${id}.mp4`, type: 'thumbnail', attempts: 0, max_attempts: 3 },
		...{ created_at: 1_700_000_000, updated_at: 1_700_000_000, error: null, note: null },
		...{ parent_id: null, position: null, progress: 0, run_after: null, subject: `file-${id}` },
		...{
			subject_id: null,
			steps: null,
			names: null,
			ending: null,
			later: null,
			waits_for_password: false,
			reason: null
		}
	};
}

/* A full page of twenty rows, the queue's page size, one of them failed. */
function page(failed: number): JobsPage {
	const jobs = Array.from({ length: 20 }, (_, at) => job(`j${at}`, at === 0 ? 'failed' : 'done'));
	return {
		...{ jobs, total: 575, counts: { failed }, tallies: { failed, done: 574, all: 575 } },
		...{ by_type: {}, names: {}, older: [], work: {}, families: {}, housekeeping: [] },
		...{ stepping_back: false, step_back_share: 25, step_back_for: null, step_back_over: [] },
		...{
			turbo_mode: false,
			working: 0,
			importing: { files: 0, asset_id: null, name: null },
			password_wanted: 0,
			failed_task: null,
			paused: false
		}
	};
}

let answer = page(1);
let asked: string[] = [];
let host: HTMLElement;
let screen: Record<string, unknown> | null = null;

beforeEach(() => {
	history.replaceState(null, '', '/settings/tasks');
	localStorage.removeItem(KEPT);
	answer = page(1);
	asked = [];
	imports.page = null;
	imports.tasks = null;
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: URL) => {
			asked.push(url.toString());
			if (!url.toString().includes('/api/jobs'))
				return { ok: false, status: 503, json: async () => ({}) } as Response;
			return { ok: true, status: 200, json: async () => answer } as Response;
		})
	);
});

afterEach(() => {
	if (screen) void unmount(screen, { outro: false });
	screen = null;
	host?.remove();
	localStorage.removeItem(KEPT);
	vi.unstubAllGlobals();
});

async function open(): Promise<HTMLDetailsElement> {
	host = document.createElement('div');
	document.body.append(host);
	screen = mount(JobsScreen, { target: host });
	await vi.waitFor(() => expect(host.querySelector('[data-glance]')).not.toBeNull());
	await tick();
	flushSync();
	return host.querySelector<HTMLDetailsElement>('details[id="tasks.queue"]')!;
}

/** The queue's rows a person sees without opening anything: those outside a shut fold. */
function visibleRows(): number {
	const list = host.querySelector('details[id="tasks.queue"] [role="tabpanel"]');
	return [...(list?.querySelectorAll('[role="row"], .row') ?? [])].filter(
		(row) => !row.closest('details:not([open])')
	).length;
}

describe('the Task Queue', () => {
	it('is folded shut on a first visit, its strip and its rows behind the fold', async () => {
		const fold = await open();
		expect(fold.open).toBe(false);
		expect(fold.querySelector('summary')?.textContent).toBe('Show the queue of 575 runs');
		expect(host.querySelector('[data-glance]')!.textContent).not.toContain('still to finish');
		expect(fold.querySelector('.filters'), 'the strip is outside the fold').not.toBeNull();
		expect(fold.querySelector('[role="tabpanel"]'), 'the list is outside the fold').not.toBeNull();
		expect(visibleRows(), 'queue rows shown while shut').toBe(0);
	});

	it('says which runs its count takes in where the line over it counts only those to finish', async () => {
		answer = { ...page(0), counts: { queued: 4195, done: 1036 } };
		answer.tallies = { queued: 10, running: 1, done: 1035, canceled: 1, all: 1047 };
		const fold = await open();
		expect(host.querySelector('[data-glance]')!.textContent).toContain(
			'11 runs still to finish, 4,195 with their steps.'
		);
		expect(fold.querySelector('summary')?.textContent).toBe(
			'Show the queue of 1,047 runs, including 1,036 that ended'
		);
	});

	it('says a failure over the fold while it is shut, and opens on the failed ones', async () => {
		const fold = await open();
		const glance = host.querySelector('[data-glance]')!;
		expect(glance.closest('details'), 'the failure is folded away').toBeNull();
		expect(glance.textContent).toContain('One run failed.');

		const show = [...glance.querySelectorAll('button')].find((one) =>
			one.textContent?.includes('Show the failed runs')
		)!;
		show.click();
		await vi.waitFor(() => expect(asked.some((one) => one.includes('state=failed'))).toBe(true));
		expect(fold.open).toBe(true);
	});

	it('names the one failed run and links the file it was on', async () => {
		answer = {
			...page(1),
			failed_task: {
				name: 'Reading file',
				subject: 'kestrel-vane.mp4',
				subject_kind: 'asset',
				subject_id: 'A1'
			}
		} as typeof answer;
		await open();
		const glance = host.querySelector('[data-glance]')!;
		expect(glance.textContent).toContain('\u201cReading file\u201d on kestrel-vane.mp4 failed.');
		expect(glance.querySelector('a')?.getAttribute('href')).toBe('/asset/A1');
	});

	it('says nothing over the fold when nothing failed and nothing folds', async () => {
		answer = page(0);
		host = document.createElement('div');
		document.body.append(host);
		screen = mount(JobsScreen, { target: host });
		await vi.waitFor(() => expect(host.querySelector('details[id="tasks.queue"]')).not.toBeNull());
		await vi.waitFor(() => expect(asked.length).toBeGreaterThan(0));
		await tick();
		expect(host.querySelector('[data-glance]')).toBeNull();
	});

	it('reads again at once for a task that ended, and not for progress within the window', async () => {
		await open();
		const reads = () => asked.filter((one) => /\/api\/jobs(\?|$)/.test(one)).length;
		const ring = async (bell: typeof jobChanges) => {
			asTheFeed(() => bell.changed());
			flushSync();
			for (let turn = 0; turn < 20; turn += 1) await tick();
		};
		const before = reads();
		await ring(jobChanges);
		expect(reads(), 'the first bell after a quiet window').toBe(before + 1);
		await ring(jobChanges);
		expect(reads(), 'progress read again inside the window').toBe(before + 1);
		await ring(jobEnds);
		expect(reads(), 'the end waited behind the window').toBe(before + 2);
	});

	it('opens as this browser last left it', async () => {
		localStorage.setItem(KEPT, 'yes');
		expect((await open()).open).toBe(true);
		// The page of twenty, all of it in sight once open: what the shut fold keeps off the tab.
		await vi.waitFor(() => expect(visibleRows()).toBe(20));
	});

	it('remembers a press that opens it', async () => {
		const fold = await open();
		fold.querySelector('summary')!.click();
		flushSync();
		expect(fold.open).toBe(true);
		expect(localStorage.getItem(KEPT)).toBe('yes');
	});

	it("opens for Activity's address, which every Watch it in Activity link carries", async () => {
		history.replaceState(null, '', '/settings/tasks?show=now');
		const fold = await open();
		await vi.waitFor(() => expect(fold.open).toBe(true));
	});

	it('opens for a link to it by its key, from another tab too', async () => {
		history.replaceState(null, '', '/settings/tasks?show=log');
		host = document.createElement('div');
		document.body.append(host);
		screen = mount(JobsScreen, { target: host });
		flushSync();
		expect(host.querySelector('details[id="tasks.queue"]'), 'drawn on the Logs tab').toBeNull();
		expect(drilldown.reveal('tasks.queue', 'tasks')).toBe(true);
		await vi.waitFor(() =>
			expect(host.querySelector<HTMLDetailsElement>('details[id="tasks.queue"]')?.open).toBe(true)
		);
	});
});
