import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { checkColumns } from '$lib/components/common/DataRows.svelte';
import {
	ACTIVITY_ACTIONS,
	ACTIVITY_COLUMNS,
	nowState,
	passTime,
	pile,
	sayLeft,
	shownState,
	stepsLeft,
	stepsLine,
	type Job,
	type JobsPage,
	type Steps
} from './family';
import { noEnd, passOf, range, record } from './testing-records';

const appCss = readFileSync('src/app.css', 'utf8');

/* ONE ROW PER FAMILY: what a folded row says about the work under it. */

let sequence = 0;

function job(over: Partial<Job> = {}): Job {
	sequence += 1;
	return {
		id: `job-${sequence}`,
		parent_id: null,
		// Where in the queue, for a job that is waiting; the server sends null once it has begun.
		position: null,
		type: 'download',
		name: 'Downloading',
		subject: 'clip.mp4',
		subject_id: null,
		state: 'done',
		progress: 1,
		attempts: 1,
		max_attempts: 3,
		error: null,
		note: null,
		run_after: null,
		created_at: sequence,
		updated_at: sequence,
		steps: null,
		names: null,
		ending: null,
		later: null,
		waits_for_password: false,
		reason: null,
		...over
	};
}

function steps(over: Partial<Steps> = {}): Steps {
	return {
		count: 8,
		by_state: { done: 7, running: 1 },
		at_least: false,
		cap: 1000,
		state: 'running',
		subject: 'clip.mp4',
		subject_id: 'a1',
		failure: null,
		...over
	};
}

describe("a folded row's line", () => {
	it('counts the steps, and each state that has any, finished first', () => {
		expect(stepsLine(steps())).toBe('8 steps: 7 done, 1 running');
	});

	it('says every state with a step in it, in one fixed order whatever order they arrived in', () => {
		const line = stepsLine(
			steps({ count: 9, by_state: { queued: 2, failed: 1, done: 5, running: 1 }, state: 'failed' })
		);
		expect(line).toBe('9 steps: 5 done, 1 failed, 1 running, 2 queued');
	});

	it('says a count that stopped at the cap as a floor', () => {
		const line = stepsLine(
			steps({ count: 1000, by_state: { done: 1000, queued: 12 }, at_least: true, state: 'queued' })
		);
		expect(line).toBe('1,000+ steps: 1,000+ done, 12 queued');
	});

	it('says nothing about steps for a row that started none, rather than "0 steps"', () => {
		expect(stepsLine(steps({ count: 0, by_state: {} }))).toBeNull();
		expect(stepsLine(null)).toBeNull();
	});

	it('says one step as one', () => {
		expect(stepsLine(steps({ count: 1, by_state: { done: 1 }, state: 'done' }))).toBe(
			'1 step: 1 done'
		);
	});
});

describe('the one state a folded row shows', () => {
	/* FAILED WINS. A download reads done the moment its file lands; its steps can still fail. */
	it("is the family's, so a failed step makes a finished download read failed", () => {
		const top = job({
			state: 'done',
			steps: steps({ by_state: { done: 7, failed: 1 }, state: 'failed' })
		});
		expect(shownState(top)).toBe('failed');
	});

	it('reads failed over running, while another step is still going', () => {
		const top = job({
			state: 'running',
			steps: steps({ by_state: { done: 6, failed: 1, running: 1 }, state: 'failed' })
		});
		expect(shownState(top)).toBe('failed');
	});

	it("is the row's own state where there is no family folded under it", () => {
		expect(shownState(job({ state: 'queued' }))).toBe('queued');
	});
});

describe('what a cancel on a folded row calls off', () => {
	it('counts the steps still to finish, and not the finished ones', () => {
		expect(stepsLeft(steps({ by_state: { done: 5, running: 1, queued: 2, blocked: 1 } }))).toBe(4);
		expect(stepsLeft(null)).toBe(0);
	});
});

describe("the Now tab's columns", () => {
	/* One declaration, read by both lists: a track sized by its content would stand the two
	   lists' columns at different x. */
	it('are sized by the column, never by what is in them', () => {
		expect(() => checkColumns(ACTIVITY_COLUMNS, ACTIVITY_ACTIONS)).not.toThrow();
		for (const column of ACTIVITY_COLUMNS) {
			expect(column.width, column.id).not.toMatch(/auto|content/);
		}
	});

	it('read Task, Progress, Time left, Status, the count beside its bar under Progress', () => {
		expect(ACTIVITY_COLUMNS.map((one) => one.id)).toEqual([
			'name',
			'bar',
			'count',
			'left',
			'status'
		]);
		expect(ACTIVITY_COLUMNS.map((one) => one.label ?? '')).toEqual([
			'Task',
			'Progress',
			'',
			'Time left',
			'Status'
		]);
		// Every column starts where its heading starts: a count ending at a far edge would stand
		// apart from its bar.
		expect(ACTIVITY_COLUMNS.filter((column) => column.align === 'end')).toEqual([]);
	});

	it('give Time left a range on two lines and the status its longest words, less in a narrow list', () => {
		const floor = (id: string) => {
			const width = ACTIVITY_COLUMNS.find((one) => one.id === id)!.width;
			const [, rem, share] = /^minmax\(min\(([\d.]+)rem, (\d+)%\)/.exec(width)!;
			return { px: Number(rem) * 16, share: Number(share) };
		};
		// Measured in the page's faces: a range is at most 298px, a state with its mark 324px.
		expect(floor('left').px).toBeGreaterThanOrEqual(298 / 2 + 16);
		expect(floor('status').px).toBeGreaterThanOrEqual(324);
		// On the whole sheet, whose list is 306px narrower than the sheet, each has its whole line.
		const sheet = /--settings-sheet-width: (\d+)rem;/.exec(appCss)![1];
		const share = (id: string) =>
			Number(/([\d.]+)fr/.exec(ACTIVITY_COLUMNS.find((one) => one.id === id)!.width)![1]);
		const all = ACTIVITY_COLUMNS.reduce((sum, one) => sum + share(one.id), 0);
		// Less the row's inset, its five gaps and the actions' track.
		const room = Number(sheet) * 16 - 306 - 20 - 5 * 16 - parseFloat(ACTIVITY_ACTIONS) * 16;
		expect((room * share('left')) / all).toBeGreaterThanOrEqual(298);
		expect((room * share('status')) / all).toBeGreaterThanOrEqual(324);
		// The floors never take the whole of a narrow list, or the name is left nothing.
		expect(floor('left').share + floor('status').share).toBeLessThan(60);
	});
});

describe('a pile on Options', () => {
	it('names the tasks the list shows and the rows it acts on, where they differ', () => {
		expect(pile(101, 77, 'failed')).toBe('77 failed, 101 with their steps');
		expect(pile(12, 12, 'failed')).toBe('12 failed');
		expect(pile(40, 5)).toBe('5, 40 with their steps');
		expect(pile(3, undefined, 'canceled')).toBe('3 canceled');
	});
});

describe('how long one pass has left, for a screen that follows it', () => {
	const pageOf = (ends: ReturnType<typeof range>, over: Partial<JobsPage> = {}) =>
		({
			families: { identify: passOf('Identify', record({ state: 'working', ends })) },
			...over
		}) as unknown as JobsPage;

	it("says its row's time, and nothing before the page is read or for a pass it lacks", () => {
		expect(passTime(pageOf(range(900, 2100)), 'identify')).toBe('about 15 to 35 minutes');
		expect(passTime(pageOf(range(900, 2100), { stepping_back: true }), 'identify')).toBe(
			'about 15 to 35 minutes, slower in eco mode'
		);
		expect(passTime(pageOf(noEnd('measuring')), 'identify')).toBe('Calculating');
		expect(passTime(pageOf(noEnd('not_priced')), 'identify')).toBeNull();
		expect(passTime(pageOf(range(1, 2)), 'scan')).toBeNull();
		expect(passTime(null, 'identify')).toBeNull();
	});

	it('is said as a line of its own, with eco mode after the time', () => {
		expect(sayLeft('about 12 hours')).toBe('About 12 hours left');
		expect(sayLeft('about 12 hours, slower in eco mode')).toBe(
			'About 12 hours left, slower in eco mode'
		);
		expect(sayLeft('Waiting for Generate.')).toBe('Waiting for Generate');
	});

	it('wears the chip of its tone', () => {
		expect((['good', 'warn', 'accent', 'plain'] as const).map(nowState)).toEqual([
			'done',
			'blocked',
			'running',
			'queued'
		]);
	});
});
