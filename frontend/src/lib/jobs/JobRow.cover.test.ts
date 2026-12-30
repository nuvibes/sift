// SPDX-License-Identifier: AGPL-3.0-or-later
/* A row of the queue opened to its steps, and where a row's name leads. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ openAsset: vi.fn() }));
vi.mock('$lib/player/asset-view', async (real) => ({
	...(await real<typeof import('$lib/player/asset-view')>()),
	openAssetInstead: mocks.openAsset
}));

import { COLUMNS, type Declared } from '$lib/components/common/DataRows.svelte';
import { words } from '$lib/design/testing.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { Job, StepsPage } from './family';
import JobRow from './JobRow.svelte';
import type { Queue } from './queue.svelte';

const DECLARED: Declared = {
	columns: ['name', 'bar', 'count', 'left', 'status'].map((id) => ({ id, width: '1fr' })),
	actions: '4rem',
	folds: true
};
const ON_A_PHONE: Declared = { ...DECLARED, columns: [{ id: 'card', width: '1fr' }] };

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function job(id: string, more: Partial<Job> = {}): Job {
	return {
		id,
		state: 'done',
		name: 'Reading file',
		type: 'thumbnail',
		attempts: 1,
		max_attempts: 3,
		created_at: 1_700_000_000,
		updated_at: 1_700_000_000,
		error: null,
		note: null,
		parent_id: null,
		position: null,
		progress: 1,
		run_after: null,
		subject: `${id} clip`,
		subject_id: null,
		steps: null,
		names: null,
		ending: null,
		later: null,
		waits_for_password: false,
		reason: null,
		...more
	};
}

const FAMILY = job('top', {
	subject: null,
	name: 'Scan the library',
	steps: {
		at_least: false,
		by_state: { done: 1, failed: 1 },
		cap: 1000,
		count: 2,
		failure: null,
		state: 'failed',
		subject: null,
		subject_id: null
	}
});

const toggle = vi.fn();
const moreSteps = vi.fn();
const onretry = vi.fn();
const oncancel = vi.fn();

function draw(row: Job, opened: StepsPage | null | 'shut' = 'shut'): void {
	const queue = {
		folded: true,
		isOpen: () => opened !== 'shut',
		stepsOf: () => (opened === 'shut' ? null : opened),
		toggle,
		moreSteps
	} as unknown as Queue;
	drawn = mount(JobRow, {
		target: host,
		props: {
			job: row,
			step: false,
			queue,
			compact: false,
			now: 1_700_000_100,
			unlocking: null,
			onunlock: () => {},
			onretry,
			oncancel
		},
		context: new Map<unknown, unknown>([[COLUMNS, phoneWidth.yes ? ON_A_PHONE : DECLARED]])
	}) as Record<string, unknown>;
	flushSync();
}

const steps = () => host.querySelector<HTMLElement>('[aria-label="Steps of Scan the library"]');
const more = () =>
	[...host.querySelectorAll('button')].find((one) => words(one) === 'Show more steps');

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

describe('a family of steps', () => {
	const page = (jobs: Job[], total = jobs.length): StepsPage => ({ at_least: false, jobs, total });

	it('stays folded, its steps counted, until its arrow is pressed', () => {
		draw(FAMILY);
		expect(words(host.querySelector('.doing'))).toBe('2 steps: 1 done, 1 failed');
		expect(steps()).toBeNull();
		host.querySelector<HTMLElement>('button[aria-expanded="false"]')!.click();
		expect(toggle).toHaveBeenCalledExactlyOnceWith('top');
	});

	it('holds a place for its steps while they are read', () => {
		draw(FAMILY, null);
		expect(host.querySelector('.steps-note .bone')).not.toBeNull();
		expect(steps()).toBeNull();
	});

	it('lists its steps by name, each tried again or canceled on its own', () => {
		const [failed, queued] = [
			job('first', { state: 'failed' }),
			job('second', { state: 'queued', attempts: 0 })
		];
		draw(FAMILY, page([failed, queued]));
		expect([...steps()!.querySelectorAll('.what')].map(words)).toEqual([
			'first clip',
			'second clip'
		]);
		expect(more(), 'more was offered past the last step').toBeUndefined();
		host.querySelector<HTMLElement>('[aria-label="Try again, first clip"]')!.click();
		expect(onretry).toHaveBeenCalledExactlyOnceWith(failed);
		host.querySelector<HTMLElement>('[aria-label="Cancel: second clip"]')!.click();
		expect(oncancel).toHaveBeenCalledExactlyOnceWith(queued);
	});

	it('offers the steps past the ones read, by its own id', () => {
		draw(FAMILY, page([job('first')], 51));
		more()!.click();
		expect(moreSteps).toHaveBeenCalledExactlyOnceWith('top');
	});
});

describe("a row's name", () => {
	it('leads a download to its row on Downloads', () => {
		draw(job('d1', { type: 'download', subject_id: 'f1' }));
		const link = host.querySelector<HTMLAnchorElement>('a.what')!;
		expect(link.getAttribute('href')).toBe('/downloads?job=d1');
		expect(words(link)).toBe('d1 clip');
	});

	it('opens the file of a finished row in place', () => {
		draw(job('t1', { subject_id: 'f1' }));
		mocks.openAsset.mockImplementation((event: MouseEvent) => event.preventDefault());
		const link = host.querySelector<HTMLAnchorElement>('a.what')!;
		expect(link.getAttribute('href')).toBe('/asset/f1');
		expect(words(link)).toBe('t1 clip');
		link.click();
		expect(mocks.openAsset.mock.calls.map(([, id]) => id)).toEqual(['f1']);
	});

	it('leads nowhere while the row still runs', () => {
		draw(job('t1', { state: 'running', subject_id: 'f1' }));
		expect(host.querySelector('a.what')).toBeNull();
		expect(words(host.querySelector('.what'))).toBe('t1 clip');
	});
});

it('says why a row failed whole, under its cells rather than in the narrow Task column', () => {
	const said = 'This task needs to know which moment of the file to picture.';
	draw(job('one', { state: 'failed', error: said, reason: said }));
	const why = host.querySelector('.why')!;
	expect(why.textContent).toBe(said);
	expect(why.closest('.cell')).toBeNull();
	expect(why.closest('.expansion')).not.toBeNull();
});

describe('a reason too long for two lines', () => {
	const said = 'The file is damaged. '.repeat(33).trim();
	let sized: (() => void)[] = [];
	const press = () => host.querySelector<HTMLElement>('.failed-why button');

	function lines(shown: number, whole: number): void {
		const why = host.querySelector('.why')!;
		Object.defineProperty(why, 'clientHeight', { value: shown, configurable: true });
		Object.defineProperty(why, 'scrollHeight', { value: whole, configurable: true });
		sized.forEach((one) => one());
		flushSync();
	}

	beforeEach(() => {
		sized = [];
		vi.stubGlobal(
			'ResizeObserver',
			class {
				constructor(ask: () => void) {
					sized.push(ask);
				}
				observe() {}
				unobserve() {}
				disconnect() {}
			}
		);
	});

	afterEach(() => vi.unstubAllGlobals());

	it.each([
		['wide', false],
		['on a phone', true]
	])('opens to the rest and folds again, %s', (_where, phone) => {
		phoneWidth.yes = phone;
		draw(job('one', { state: 'failed', error: said, reason: said }));
		expect(press(), 'offered before anything was cut').toBeNull();
		lines(38, 114);
		expect(words(press())).toBe('Show more');
		expect(press()!.getAttribute('aria-label')).toBe('Show more: why one clip failed');
		press()!.click();
		flushSync();
		expect(host.querySelector('.why')!.classList.contains('open')).toBe(true);
		expect(words(press())).toBe('Show less');
		press()!.click();
		flushSync();
		expect(host.querySelector('.why')!.classList.contains('open')).toBe(false);
	});

	it('offers nothing where two lines hold it', () => {
		draw(job('one', { state: 'failed', error: said, reason: said }));
		lines(38, 38);
		expect(press()).toBeNull();
	});
});

/** How far each cell of the row runs. */
const runs = () =>
	[...host.querySelectorAll<HTMLElement>('.cell:not(.do)')].map((one) => one.style.gridColumnEnd);

it('runs when a row ended on under Time left, and keeps that for a row waiting for its moment', () => {
	draw(job('one'));
	expect(runs()).toEqual(['span 2', 'span 2', '']);
	host.innerHTML = '';
	const later = { at: 1_700_000_160, why: 'settling', said: 'Waiting.', folders: [] } as const;
	draw(job('two', { state: 'queued', later: { ...later, folders: [] } }));
	expect(runs()).toEqual(['span 2', '', '', '']);
});

it("runs a row's name on under the empty bar, and keeps a running row's bar under Progress", () => {
	draw(job('one', { state: 'running', progress: 0.4 }));
	expect(runs()).toEqual(['span 2', '', '', '']);
	expect(host.querySelectorAll('[role="progressbar"]')).toHaveLength(1);
});

it('keeps why a row waits beside its name', () => {
	draw(job('one', { state: 'queued', error: 'Waiting for space.' }));
	expect(host.querySelector('.why')!.closest('.cell')).not.toBeNull();
});

it('says why a row failed with the file it names as a link', () => {
	const said = { href: null, gone: false, rest: [], lead: '' };
	draw(
		job('t1', {
			state: 'failed',
			reason: 'marram.mp4 is damaged.',
			names: {
				title: [],
				note: [],
				which: [],
				reason: [
					{ ...said, text: 'marram.mp4', kind: 'asset', id: 'f7' },
					{ ...said, text: ' is damaged.', kind: null, id: null }
				]
			}
		})
	);
	const why = host.querySelector('.why')!;
	expect(words(why)).toBe('marram.mp4 is damaged.');
	expect(why.querySelector('a')?.getAttribute('href')).toBe('/asset/f7');
});

it.each([
	['wide', false],
	['on a phone', true]
])('says under the name what a canceled task had done, %s', (_where, phone) => {
	phoneWidth.yes = phone;
	const note = 'Deleted 192 files from disk. Stopped with 808 files still to do.';
	draw(job('one', { subject: null, name: 'Delete 1,000 files', state: 'canceled', note }));
	expect(words(host.querySelector('.what'))).toBe('Delete 1,000 files');
	expect(words(host.querySelector('.doing'))).toBe(note);
	expect(host.querySelector('.card') !== null).toBe(phone);
});

describe('how a run ended, and what a waiting one waits for', () => {
	const chip = () => words(host.querySelector('.badge'));

	it.each([
		[null, 'Done'],
		['partly', 'Partly done'],
		['nothing_to_do', 'Up to date'],
		['no_longer_applies', 'No longer needed']
	] as const)('says a done run that ended %s as %s', (ending, said) => {
		draw(job('one', { state: 'done', ending }));
		expect(chip()).toBe(said);
	});

	it('says a scheduled run is scheduled and when, and never Queued', () => {
		const at = 1_700_000_100 + 14 * 3600;
		const later = { at, why: 'schedule', said: 'Waiting.', folders: [] } as const;
		draw(job('one', { state: 'queued', run_after: at, later: { ...later, folders: [] } }));
		expect([chip(), words(host.querySelector('.scheduled'))]).toEqual([
			'Scheduled',
			'starts in 14 hours'
		]);
	});

	it('says a run a press put off to quiet hours starts when they begin', () => {
		const at = 1_700_000_100 + 6 * 3600;
		const later = {
			at,
			why: 'quiet_hours',
			said: 'Waiting for quiet hours.',
			folders: []
		} as const;
		draw(job('one', { state: 'queued', later: { ...later, folders: [] } }));
		expect([chip(), words(host.querySelector('.scheduled'))]).toEqual([
			'Scheduled',
			'starts in 6 hours'
		]);
	});

	it('gives a canceled run no start, whatever hour it had', () => {
		draw(job('one', { state: 'canceled', run_after: 1_700_000_100 + 6 * 3600 }));
		expect(chip()).toBe('Canceled');
		expect(host.querySelector('.scheduled')).toBeNull();
	});

	it('says what a run put off waits for, with no countdown to a moment that moves', () => {
		const said = 'Waiting for changes to the library to finish.';
		const at = 1_700_000_160;
		draw(
			job('one', {
				state: 'queued',
				run_after: at,
				later: { at, why: 'settling', said, folders: [] }
			})
		);
		expect([chip(), words(host.querySelector('.scheduled'))]).toEqual([
			'Waiting for changes',
			'Waiting for changes to the library to finish'
		]);
	});
});
