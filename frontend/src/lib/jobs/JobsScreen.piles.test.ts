/* Activity's Options over whole piles of tasks: cancel what is queued, resume or clear what was
 * canceled, try the failed again or clear them, each with the count it acted on said after. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { imports } from '$lib/library/imports.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import type { Job, JobsPage } from './family';
import JobsScreen from './JobsScreen.svelte';

function job(id: string, state: Job['state'], name: string, over: Partial<Job> = {}): Job {
	return {
		id,
		state,
		name,
		type: 'face_scan',
		attempts: 0,
		max_attempts: 3,
		ending: null,
		later: null,
		created_at: 1_700_000_000,
		updated_at: 1_700_000_000,
		error: null,
		note: null,
		parent_id: null,
		position: null,
		progress: 0,
		run_after: null,
		subject: name,
		subject_id: null,
		steps: null,
		names: null,
		waits_for_password: false,
		reason: null,
		...over
	};
}

type Family = JobsPage['families'][string];

function family(over: Partial<Family>): Family {
	return {
		label: 'Identify',
		types: ['face_scan', 'watermark_read'],
		paused: false,
		runs: [{ task: 'identify', parts: null }],
		on: true,
		ready: true,
		problem: null,
		quick_seconds: 600,
		slow_seconds: 1200,
		at_least: false,
		sample: 200,
		at_once: 12,
		waiting_for: [],
		outstanding: 23,
		waiting: 270,
		done: 9000,
		total: 9270,
		reason: null,
		parts: [
			{
				type: 'face_scan',
				caption: 'files looked at for faces',
				on: true,
				paused: true,
				done: 4500,
				total: 4635
			},
			{
				type: 'watermark_read',
				caption: 'files read for watermarks',
				on: false,
				paused: false,
				done: 4500,
				total: 4635
			}
		],
		task: 'identify',
		time_unknown: null,
		pace: null,
		for_task: null,
		failed: 0,
		last_error: null,
		running: 3,
		...over
	} as Family;
}

/* How many tasks are canceled, which the dialogs word as one or as several. */
let canceled = 12717;

function page(paused: boolean): JobsPage {
	return {
		jobs: [
			job('j1', 'paused', 'kestrel-vane.mp4'),
			job('j2', 'failed', 'Checking what to identify', {
				subject: null,
				steps: {
					count: 3,
					by_state: { failed: 1, done: 2 },
					at_least: false,
					cap: 1000,
					state: 'failed',
					subject: 'kestrel-vane.mp4',
					subject_id: null,
					failure: {
						name: 'Identifying file',
						reason: 'exit code 69',
						subject: 'kestrel-vane.mp4',
						attempts: 3
					}
				}
			})
		],
		total: 2,
		counts: { queued: 40, failed: 101, canceled },
		tallies: { queued: 5, failed: 77, canceled: 43, all: 125 },
		by_type: {},
		names: {},
		older: [],
		work: {},
		families: { identify: family({ paused }) },
		housekeeping: [
			{
				job_type: 'dedup_scan',
				label: 'Near duplicates',
				task: 'duplicates',
				failed: 0,
				last_error: null,
				last_job: null,
				later: null,
				last_seconds: 30,
				last_started_at: 1_700_000_000,
				last_state: 'done',
				outstanding: 0,
				quick_seconds: null,
				reason: null,
				running: 0,
				slow_seconds: null
			}
		],
		stepping_back: false,
		step_back_share: 25,
		step_back_for: null,
		step_back_over: [],
		turbo_mode: false,
		working: 0,
		password_wanted: 0,
		failed_task: null,
		paused
	} as JobsPage;
}

let posted: string[] = [];
let refuse = false;
let host: HTMLElement;
let screen: Record<string, unknown> | null = null;

const TASK = {
	name: 'Reading file',
	subject: 'kestrel-vane.mp4',
	subject_kind: 'asset',
	subject_id: 'A1'
};

const ANSWERS: Record<string, unknown> = {
	'/api/jobs/cancel-all': { stopped: 1, task: TASK },
	'/api/jobs/cancel-work': { stopped: 1, task: TASK },
	'/api/jobs/retry-canceled': { retried: 12717 },
	'/api/jobs/clear-canceled': { cleared: 1, task: TASK },
	'/api/jobs/retry-failed': { retried: 101 },
	'/api/jobs/clear-failed': { cleared: 1, task: TASK }
};

beforeEach(() => {
	history.replaceState(null, '', '/settings/tasks');
	posted = [];
	refuse = false;
	canceled = 12717;
	imports.page = null;
	imports.problem = null;
	imports.live = false;
	imports.forgetRefusal();
	vi.spyOn(toasts, 'show').mockImplementation(() => 0 as never);
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: URL, init?: RequestInit) => {
			const path = new URL(url.toString(), 'http://sift.invalid').pathname;
			const reply = (body: unknown, status = 200) =>
				({ ok: status < 400, status, json: async () => body }) as Response;
			if (init?.method === 'POST') {
				posted.push(path);
				if (refuse) return reply({ detail: 'no' }, 500);
				return reply(ANSWERS[path] ?? { paused: false, types: [] });
			}
			if (path === '/api/jobs') return reply(page(false));
			return reply({}, 503);
		})
	);
});

afterEach(() => {
	if (screen) void unmount(screen, { outro: false });
	screen = null;
	host?.remove();
	document.body
		.querySelectorAll('[role="menu"], [role="alertdialog"], [role="dialog"]')
		.forEach((one) => one.remove());
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

async function open(): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	screen = mount(JobsScreen, { target: host });
	await vi.waitFor(() => expect(host.textContent).toContain('Identify'));
	flushSync();
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();

async function fromOptions(starts: string): Promise<void> {
	const door = [...host.querySelectorAll<HTMLElement>('button')].find((one) =>
		one.textContent?.includes('Options')
	)!;
	door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	await vi.waitFor(() => expect(document.querySelector('[role="menu"]')).not.toBeNull());
	const row = [...document.querySelectorAll<HTMLElement>('[role="menu"] [role="menuitem"]')].find(
		(one) => words(one).startsWith(starts)
	);
	expect(row, starts).toBeTruthy();
	row!.click();
	flushSync();
}

async function confirm(label: string): Promise<void> {
	await vi.waitFor(() =>
		expect(
			[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')].some(
				(one) => words(one) === label
			)
		).toBe(true)
	);
	[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
		.find((one) => words(one) === label)
		?.click();
	flushSync();
}

const said = () => vi.mocked(toasts.show).mock.calls.map(([message]) => wordsOf(message));

it('names the pass that could not be paused', async () => {
	await open();
	refuse = true;
	const pause = host.querySelector<HTMLButtonElement>('button[aria-label="Pause: Identify"]');
	expect(pause, 'no press on the pass').not.toBeNull();
	pause!.click();
	await vi.waitFor(() => expect(said()).toContain("Couldn't pause Identify"));
});

it('names the one task a canceled pass stopped, with its file', async () => {
	await open();
	const cancel = host.querySelector<HTMLButtonElement>('button[aria-label="Cancel: Identify"]');
	expect(cancel, 'no Cancel on the pass').not.toBeNull();
	cancel!.click();
	flushSync();
	await confirm('Cancel tasks');
	await vi.waitFor(() =>
		expect(said()).toContain('The task \u201cReading file\u201d on kestrel-vane.mp4 was canceled')
	);
});

it('says there was nothing left to cancel when the pass had already ended', async () => {
	const answer = ANSWERS['/api/jobs/cancel-work'];
	ANSWERS['/api/jobs/cancel-work'] = { stopped: 0, task: null };
	try {
		await open();
		host.querySelector<HTMLButtonElement>('button[aria-label="Cancel: Identify"]')!.click();
		flushSync();
		await confirm('Cancel tasks');
		await vi.waitFor(() => expect(said()).toEqual(['There were no tasks left to cancel']));
	} finally {
		ANSWERS['/api/jobs/cancel-work'] = answer;
	}
});

describe('the piles behind Options', () => {
	it('cancels everything queued after asking, and says how many', async () => {
		await open();

		await fromOptions('Cancel the');
		await confirm('Cancel all tasks');

		await vi.waitFor(() =>
			expect(said()).toContain('The task \u201cReading file\u201d on kestrel-vane.mp4 was canceled')
		);
		expect(posted).toContain('/api/jobs/cancel-all');
	});

	it('asks about one canceled task as one', async () => {
		canceled = 1;
		await open();

		await fromOptions('Resume the');
		await vi.waitFor(() =>
			expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain(
				'Resume the canceled task?'
			)
		);
	});

	it('resumes what was canceled after asking', async () => {
		await open();

		await fromOptions('Resume the');
		await confirm('Resume tasks');

		await vi.waitFor(() => expect(said()).toContain('12,717 canceled tasks resumed'));
	});

	it('clears what was canceled after asking', async () => {
		await open();

		await fromOptions('Clear the');
		await confirm('Clear tasks');

		await vi.waitFor(() =>
			expect(said()).toContain(
				'The canceled task \u201cReading file\u201d on kestrel-vane.mp4 was cleared'
			)
		);
		expect(posted).toContain('/api/jobs/clear-canceled');
	});

	it('tries the failed again straight away', async () => {
		await open();

		await fromOptions('Try again');

		await vi.waitFor(() => expect(said()).toContain('101 tasks are queued to run again'));
	});

	it('names and links the one task any press took, and leaves out a file it was not told', async () => {
		await open();
		const before = { ...ANSWERS };
		Object.assign(ANSWERS, {
			'/api/jobs/retry-failed': { retried: 1, task: TASK },
			'/api/jobs/clear-canceled': { cleared: 1, task: { name: 'Reading file', subject: null } }
		});
		await fromOptions('Try again');
		await vi.waitFor(() =>
			expect(said()).toContain(
				'The task \u201cReading file\u201d on kestrel-vane.mp4 is queued to run again'
			)
		);
		expect(vi.mocked(toasts.show).mock.calls[0][0]).toContainEqual({
			kind: 'asset',
			id: 'A1',
			text: 'kestrel-vane.mp4'
		});
		await fromOptions('Clear the');
		await confirm('Clear tasks');
		await vi.waitFor(() =>
			expect(said()).toContain('The canceled task \u201cReading file\u201d was cleared')
		);
		Object.assign(ANSWERS, before);
	});

	it('says so when a pile could not be canceled, resumed or cleared', async () => {
		await open();
		refuse = true;

		await fromOptions('Cancel the');
		await confirm('Cancel all tasks');
		await vi.waitFor(() => expect(said()).toContain("Couldn't cancel the tasks"));

		await fromOptions('Resume the');
		await confirm('Resume tasks');
		await vi.waitFor(() => expect(said()).toContain("Couldn't resume the canceled tasks"));

		await fromOptions('Clear the');
		await confirm('Clear tasks');
		await vi.waitFor(() => expect(said()).toContain("Couldn't clear the tasks"));
	});
});
