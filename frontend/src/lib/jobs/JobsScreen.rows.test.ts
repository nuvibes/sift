/* Clearing the failed pile and trying it again, and a single task's own Try again and Cancel on
 * its row, each with what is said when the server refuses. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { imports } from '$lib/library/imports.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { toasts } from '$lib/shell/toasts.svelte';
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

function page(paused: boolean): JobsPage {
	return {
		jobs: [
			job('j1', 'paused', 'kestrel-vane.mp4'),
			job('j3', 'queued', 'heron-pier.mp4'),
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
		total: 3,
		counts: { queued: 40, failed: 101, canceled: 12717 },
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

const ANSWERS: Record<string, unknown> = {
	'/api/jobs/cancel-all': { stopped: 1 },
	'/api/jobs/retry-canceled': { retried: 12717 },
	'/api/jobs/clear-canceled': { cleared: 1 },
	'/api/jobs/retry-failed': { retried: 101 },
	'/api/jobs/clear-failed': { cleared: 1 }
};

beforeEach(() => {
	history.replaceState(null, '', '/settings/tasks');
	posted = [];
	refuse = false;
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

async function fromOptions(starts: string, also = ''): Promise<void> {
	const door = [...host.querySelectorAll<HTMLElement>('button')].find((one) =>
		one.textContent?.includes('Options')
	)!;
	door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	await vi.waitFor(() => expect(document.querySelector('[role="menu"]')).not.toBeNull());
	const row = [...document.querySelectorAll<HTMLElement>('[role="menu"] [role="menuitem"]')].find(
		(one) => words(one).startsWith(starts) && words(one).includes(also)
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

const rowButton = (label: string) =>
	host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);

describe('the failed pile', () => {
	it('is cleared from Options, saying how many', async () => {
		ANSWERS['/api/jobs/clear-failed'] = { cleared: 3 };
		await open();

		await fromOptions('Clear the', 'failed');

		await vi.waitFor(() => expect(said()).toContain('3 failed tasks were cleared'));
		expect(posted).toContain('/api/jobs/clear-failed');
		ANSWERS['/api/jobs/clear-failed'] = { cleared: 1 };
	});

	it('says so when it could not be cleared', async () => {
		refuse = true;
		await open();

		await fromOptions('Clear the', 'failed');

		await vi.waitFor(() => expect(said()).toContain("Couldn't clear the tasks"));
	});

	it('says so when it could not be tried again', async () => {
		refuse = true;
		await open();

		await fromOptions('Try again');

		await vi.waitFor(() => expect(said()).toContain("Couldn't run the failed tasks again"));
	});
});

describe("a task's own row", () => {
	it('tries a failed task again with its own press', async () => {
		await open();
		const again = [
			...host.querySelectorAll<HTMLButtonElement>('button[aria-label^="Try again, "]')
		][0];
		expect(again, 'no Try again on a failed row').toBeDefined();

		again.click();

		await vi.waitFor(() => expect(posted).toContain('/api/jobs/j2/retry'));
	});

	it('says so when the task could not be tried again', async () => {
		refuse = true;
		await open();

		[...host.querySelectorAll<HTMLButtonElement>('button[aria-label^="Try again, "]')][0].click();

		await vi.waitFor(() =>
			expect(said()).toContain("Couldn't run the task \u201cChecking what to identify\u201d again")
		);
	});

	it('asks before canceling a task, then cancels it', async () => {
		await open();
		// The task's own row, not the Identify pass above the list, which has a Cancel of its own.
		const cancel = rowButton('Cancel: heron-pier.mp4')!;
		expect(cancel, 'no Cancel on the row').not.toBeNull();

		cancel.click();
		flushSync();
		expect(posted.some((path) => path.endsWith('/cancel'))).toBe(false);
		await confirm('Cancel task');

		await vi.waitFor(() => expect(posted.includes('/api/jobs/j3/cancel')).toBe(true));
	});

	it('says so when the task could not be canceled', async () => {
		refuse = true;
		await open();

		rowButton('Cancel: heron-pier.mp4')!.click();
		flushSync();
		await confirm('Cancel task');

		await vi.waitFor(() => expect(said()).toContain("Couldn't cancel heron-pier.mp4"));
	});
});
