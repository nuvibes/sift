/* The queue on Tasks and Activity read again by itself, narrowed to one type, paged by number and
 * drawn compact, the screen's own tabs pressed, and a cancel the server refuses. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { imports } from '$lib/library/imports.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { pressWithMouse } from '../../test-setup';
import type { Job, JobsPage } from './family';
import JobsScreen from './JobsScreen.svelte';

function job(id: string, over: Partial<Job> = {}): Job {
	return {
		id,
		state: 'running',
		name: `${id}.mp4`,
		type: 'thumbnail',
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
		subject: `${id}.mp4`,
		subject_id: null,
		steps: null,
		names: null,
		waits_for_password: false,
		reason: null,
		...over
	};
}

type Family = JobsPage['families'][string];

const IDENTIFY = {
	label: 'Identify',
	types: ['face_scan'],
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
	parts: [],
	task: 'identify',
	time_unknown: null,
	pace: null,
	for_task: null,
	failed: 0,
	last_error: null,
	running: 3
} as unknown as Family;

function page(over: Partial<JobsPage> = {}): JobsPage {
	return {
		jobs: [job('quillmoss')],
		total: 1,
		counts: { running: 1 },
		tallies: { running: 1, all: 1 },
		by_type: {},
		names: { thumbnail: 'Making a preview', face_scan: 'Looking for faces' },
		older: [],
		work: {},
		families: {},
		housekeeping: [],
		stepping_back: false,
		step_back_share: 25,
		step_back_for: null,
		step_back_over: [],
		turbo_mode: false,
		working: 0,
		password_wanted: 0,
		failed_task: null,
		paused: false,
		...over
	};
}

/* jsdom has no pointer capture, which the list of types asks about on a press. */
if (typeof Element.prototype.hasPointerCapture !== 'function') {
	Element.prototype.hasPointerCapture = () => false;
}

let answer: (asked: URLSearchParams) => JobsPage;
/** The question of every read of the queue, oldest first. */
let reads: URLSearchParams[] = [];
let posted: string[] = [];
let host: HTMLElement;
let screen: Record<string, unknown> | null = null;

beforeEach(() => {
	history.replaceState(null, '', '/settings/tasks');
	localStorage.clear();
	reads = [];
	posted = [];
	answer = () => page();
	imports.page = null;
	imports.problem = null;
	imports.live = false;
	imports.forgetRefusal();
	vi.stubGlobal(
		'fetch',
		vi.fn(async (address: URL, init?: RequestInit) => {
			const url = new URL(address.toString(), 'http://sift.invalid');
			if (init?.method === 'POST') posted.push(url.pathname);
			else if (url.pathname === '/api/jobs') {
				reads.push(url.searchParams);
				return { ok: true, status: 200, json: async () => answer(url.searchParams) } as Response;
			}
			// Everything round the queue, and every press: refused.
			return { ok: false, status: 503, json: async () => ({}) } as Response;
		})
	);
});

afterEach(() => {
	if (screen) void unmount(screen, { outro: false });
	screen = null;
	Reflect.deleteProperty(document, 'visibilityState');
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

async function settle() {
	for (let turn = 0; turn < 20; turn += 1) await tick();
	flushSync();
}

async function open(): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	screen = mount(JobsScreen, { target: host });
	flushSync();
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelector('.filters [role="tab"] .count')).not.toBeNull();
	});
}

const list = () => host.querySelector<HTMLElement>('details[id="tasks.queue"] [role="tabpanel"]');
const last = () => reads[reads.length - 1];

function tab(label: string): HTMLElement | undefined {
	return [...host.querySelectorAll<HTMLElement>('.activity-tabs [role="tab"]')].find((one) =>
		words(one).includes(label)
	);
}

describe('reading the queue again', () => {
	it('is by itself every five seconds while a task is outstanding', async () => {
		vi.useFakeTimers();
		await open();
		const before = reads.length;

		await vi.advanceTimersByTimeAsync(5000);
		expect(reads).toHaveLength(before + 1);
		await vi.advanceTimersByTimeAsync(5000);
		expect(reads).toHaveLength(before + 2);
	});

	it('is never by itself while nothing is outstanding', async () => {
		vi.useFakeTimers();
		answer = () => page({ jobs: [], total: 0, counts: { done: 4 }, tallies: { done: 4, all: 4 } });
		await open();
		const before = reads.length;

		await vi.advanceTimersByTimeAsync(30_000);

		expect(reads).toHaveLength(before);
	});

	it('is on coming back to the window, and not while the page is hidden', async () => {
		await open();
		const before = reads.length;

		Object.defineProperty(document, 'visibilityState', {
			configurable: true,
			get: () => 'hidden'
		});
		document.dispatchEvent(new Event('visibilitychange'));
		await settle();
		expect(reads).toHaveLength(before);

		Reflect.deleteProperty(document, 'visibilityState');
		window.dispatchEvent(new Event('focus'));
		await vi.waitFor(() => expect(reads).toHaveLength(before + 1));
	});
});

it('puts Activity away on another tab of its own, and reads it afresh on the way back', async () => {
	await open();
	const before = reads.length;

	tab('Logs')?.click();
	flushSync();
	expect(list()).toBeNull();
	window.dispatchEvent(new Event('focus'));
	await settle();
	expect(reads).toHaveLength(before);

	tab('Tasks')?.click();
	flushSync();
	expect(list()).not.toBeNull();
	await vi.waitFor(() => expect(reads).toHaveLength(before + 1));
});

describe('the Type choice', () => {
	async function pick(label: string) {
		const door = host.querySelector<HTMLElement>('.filters [aria-label="Type"]');
		pressWithMouse(door);
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="option"]')).not.toBeNull();
		});
		const row = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find(
			(one) => words(one) === label
		);
		expect(row, `no type is called ${label}`).toBeTruthy();
		pressWithMouse(row);
		flushSync();
	}

	it('asks for one type of task, says when there is none, and goes back to all', async () => {
		answer = (asked) =>
			asked.get('type') === 'face_scan'
				? page({ jobs: [], total: 0, tallies: { all: 0 } })
				: page();
		await open();

		await pick('Looking for faces');
		await vi.waitFor(() => {
			flushSync();
			expect(words(list())).toBe('No runs of this type.');
		});
		expect(last().get('type')).toBe('face_scan');

		await pick('Everything');
		await vi.waitFor(() => {
			flushSync();
			expect(list()?.textContent).toContain('quillmoss.mp4');
		});
		expect(last().get('type')).toBeNull();
	});

	it('says there is none in the state chosen, where a state is chosen too', async () => {
		answer = (asked) =>
			asked.get('type') === 'face_scan'
				? page({ jobs: [], total: 0, tallies: { all: 0 } })
				: page();
		await open();
		[...host.querySelectorAll<HTMLElement>('.filters [role="tab"]')]
			.find((one) => words(one).includes('In progress'))
			?.click();
		await vi.waitFor(() => expect(last().get('state')).toBe('running'));

		await pick('Looking for faces');

		await vi.waitFor(() => {
			flushSync();
			expect(words(list())).toBe('No runs of this type in this state.');
		});
	});
});

describe('the pages of the queue', () => {
	const TOTAL = 90;

	beforeEach(() => {
		answer = (asked) => {
			const from = Number(asked.get('offset'));
			const rows = Array.from({ length: Math.min(20, TOTAL - from) }, (_, at) =>
				job(`row-${from + at + 1}`)
			);
			return page({ jobs: rows, total: TOTAL, tallies: { running: TOTAL, all: TOTAL } });
		};
	});

	async function turn(label: string, offset: number) {
		await vi.waitFor(() => {
			flushSync();
			const button = host.querySelector<HTMLButtonElement>(`.pager [aria-label="${label}"]`);
			expect(button, `the pager has no ${label}`).not.toBeNull();
		});
		host.querySelector<HTMLButtonElement>(`.pager [aria-label="${label}"]`)?.click();
		await vi.waitFor(() => {
			flushSync();
			expect(list()?.textContent).toContain(`row-${offset + 1}.mp4`);
		});
		expect(last().get('offset')).toBe(String(offset));
		expect(last().get('limit')).toBe('20');
	}

	it('turn by the arrows, to either end, and by number', async () => {
		await open();

		await turn('Next page', 20);
		await turn('Go to the last page', 80);
		expect(words(host.querySelector('.pager .where'))).toContain('81-90');
		await turn('Previous page', 60);
		await turn('Show page 3', 40);
		await turn('Go to the first page', 0);
	});

	it('are not offered where one page holds every task', async () => {
		answer = () => page();
		await open();

		expect(list()?.textContent).toContain('quillmoss.mp4');
		expect(host.querySelector('.pager')).toBeNull();
	});
});

it('draws the rows compact from Options, and full again', async () => {
	await open();
	const door = [...host.querySelectorAll<HTMLElement>('.filters button')].find((one) =>
		words(one).includes('Options')
	);
	door?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	const choice = () =>
		[...document.querySelectorAll<HTMLElement>('[role="menuitemcheckbox"]')].find((one) =>
			words(one).includes('Compact rows')
		);
	await vi.waitFor(() => {
		flushSync();
		expect(choice()).toBeTruthy();
	});
	expect(choice()?.getAttribute('aria-checked')).toBe('false');
	expect(list()?.querySelector('.subject.compact')).toBeNull();

	choice()?.click();
	await settle();
	expect(list()?.querySelector('.subject.compact')).not.toBeNull();

	// The menu stays up on a checked row, so the way back is the same press.
	expect(choice()?.getAttribute('aria-checked')).toBe('true');
	choice()?.click();
	await settle();
	expect(list()?.querySelector('.subject.compact')).toBeNull();
});

it('names the pass whose tasks could not be canceled', async () => {
	answer = () => page({ families: { identify: IDENTIFY } });
	await open();
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelector('[aria-label="Cancel: Identify"]')).not.toBeNull();
	});
	host.querySelector<HTMLButtonElement>('[aria-label="Cancel: Identify"]')?.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="alertdialog"] .confirm')).not.toBeNull();
	});
	document.querySelector<HTMLButtonElement>('[role="alertdialog"] .confirm')?.click();

	await vi.waitFor(() =>
		expect(toasts.items.map((one) => one.message)).toContain("Couldn't cancel Identify")
	);
	expect(posted).toEqual(['/api/jobs/cancel-work']);
	toasts.clear();
});
