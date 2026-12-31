/* The queue on Tasks and Activity read again by itself, narrowed to one type, paged by number and
 * drawn compact, and the screen's own tabs pressed. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { jobChanges } from '$lib/library/changes.svelte';
import { imports } from '$lib/library/imports.svelte';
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
		ending: null,
		later: null,
		waits_for_password: false,
		pausing: false,
		reason: null,
		...over
	};
}

function page(over: Partial<JobsPage> = {}): JobsPage {
	return {
		jobs: [job('quillmoss')],
		total: 1,
		counts: { running: 1 },
		tallies: { running: 1, all: 1 },
		runs: { unfinished: 1, paused: 0, to_pause: 1 },
		by_type: {},
		names: { thumbnail: 'Making a preview', face_scan: 'Looking for faces' },
		older: [],
		work: {},
		families: {},
		housekeeping: [],
		checking_database: false,
		stepping_back: false,
		step_back_share: 25,
		step_back_for: null,
		step_back_over: [],
		turbo_mode: false,
		importing: { files: 0, asset_id: null, name: null },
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
let host: HTMLElement;
let screen: Record<string, unknown> | null = null;

beforeEach(() => {
	history.replaceState(null, '', '/settings/tasks');
	localStorage.clear();
	reads = [];
	answer = () => page();
	imports.page = null;
	imports.tasks = null;
	imports.problem = null;
	imports.live = false;
	imports.forgetRefusal();
	vi.stubGlobal(
		'fetch',
		vi.fn(async (address: URL, init?: RequestInit) => {
			const url = new URL(address.toString(), 'http://sift.invalid');
			if (init?.method !== 'POST' && url.pathname === '/api/jobs') {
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
		expect(host.querySelector('.queue [role="tab"] .count')).not.toBeNull();
	});
}

const list = () => host.querySelector<HTMLElement>('.queue [role="tabpanel"]');
const last = () => reads[reads.length - 1];

function tab(label: string): HTMLElement | undefined {
	return [...host.querySelectorAll<HTMLElement>('.activity-tabs [role="tab"]')].find((one) =>
		words(one).includes(label)
	);
}

describe('reading the queue again', () => {
	it('is never by itself: a task that moves rings for it', async () => {
		vi.useFakeTimers();
		await open();
		const before = reads.length;

		await vi.advanceTimersByTimeAsync(30_000);
		expect(reads).toHaveLength(before);

		jobChanges.changed();
		await vi.advanceTimersByTimeAsync(100);
		expect(reads).toHaveLength(before + 1);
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
		const door = host.querySelector<HTMLElement>('.queue [aria-label="Type"]');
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
		[...host.querySelectorAll<HTMLElement>('.queue [role="tab"]')]
			.find((one) => words(one).includes('In progress'))
			?.click();
		await vi.waitFor(() => expect(last().get('state')).toBe('running'));

		await pick('Looking for faces');

		await vi.waitFor(() => {
			flushSync();
			expect(words(list())).toBe('No runs of this type with this status.');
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
	const door = [...host.querySelectorAll<HTMLElement>('.queue .narrow button')].find((one) =>
		one.getAttribute('aria-label')?.startsWith('What you can do')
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
	expect(list()?.querySelector('.task-row.compact')).toBeNull();

	choice()?.click();
	await settle();
	expect(list()?.querySelector('.task-row.compact')).not.toBeNull();

	// The menu stays up on a checked row, so the way back is the same press.
	expect(choice()?.getAttribute('aria-checked')).toBe('true');
	choice()?.click();
	await settle();
	expect(list()?.querySelector('.task-row.compact')).toBeNull();
});
