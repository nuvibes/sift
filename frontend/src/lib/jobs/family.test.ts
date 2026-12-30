import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { checkColumns } from '$lib/components/common/DataRows.svelte';
import { CALCULATING_FIRST_FILES, COUNTING_THE_LIBRARY as COUNTING } from './calculating';
import {
	ACTIVITY_ACTIONS,
	ACTIVITY_COLUMNS,
	chores,
	NOT_ENOUGH,
	UP_TO_DATE,
	nowState,
	pile,
	sayLeft,
	passes,
	shownState,
	stageTime,
	stepsLeft,
	stepsLine,
	SUB_TASK_OFF,
	WAITING_FOR_RUNTIME,
	type Job,
	type JobsPage,
	type Steps
} from './family';

const appCss = readFileSync('src/app.css', 'utf8');

/* ONE ROW PER FAMILY: what a folded row says about the work under it. */

let sequence = 0;

function job(over: Partial<Job> = {}): Job {
	sequence += 1;
	return {
		id: `job-${sequence}`,
		parent_id: null,
		ending: null,
		later: null,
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

/* ---------------------------------------------------------------------------------------------
 * THE LONG PASSES, and the two things the line must not say that are not true. */

type Work = NonNullable<JobsPage['work']>[string];
type Family = NonNullable<JobsPage['families']>[string];

function kind(over: Partial<Work> = {}): Work {
	return {
		done: 0,
		outstanding: 0,
		later: 0,
		failed: 0,
		waiting: null,
		left_units: 0,
		total: null,
		...over
	};
}

function page(
	families: Record<string, Partial<Family>>,
	work: Record<string, Work> = {}
): JobsPage {
	return {
		jobs: [],
		total: 0,
		counts: {},
		tallies: {},
		by_type: {},
		names: {},
		older: [],
		work,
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
		families: Object.fromEntries(
			Object.entries(families).map(([key, one]) => {
				// The server attributes these itself; a test that does not say them gets the same
				// sum over the family's types the client would make.
				const types = one.types ?? [];
				const outstanding = types.reduce((n, type) => n + (work[type]?.outstanding ?? 0), 0);
				const waiting = types.reduce(
					(n, type) =>
						n +
						(work[type]
							? (work[type].waiting ?? Math.ceil(work[type].left_units ?? work[type].outstanding))
							: 0),
					0
				);
				return [
					key,
					{
						label: key,
						types: [],
						paused: false,
						runs: [],
						eta_seconds: null,
						on: true,
						ready: true,
						problem: null,
						quick_seconds: null,
						slow_seconds: null,
						at_least: false,
						sample: 0,
						at_once: 12,
						waiting_for: [],
						outstanding,
						waiting,
						done: 0,
						total: 0,
						reason: null,
						parts: [],
						task: null,
						later: null,
						time_unknown: null,
						pace: null,
						for_task: null,
						waiting_for_task: 0,
						failed: 0,
						last_error: null,
						running: 0,
						...one,
						waiting_files: one.waiting_files ?? one.waiting ?? waiting
					}
				];
			})
		)
	};
}

describe('the bar, which is done over what wants doing', () => {
	it('is full on a finished library rather than empty', () => {
		/* A library with nothing outstanding is not at 0 percent. */
		const [one] = passes(
			page(
				{ generate: { label: 'Generate', types: ['thumbnail'], done: 100000, total: 100000 } },
				{ thumbnail: kind({ waiting: 0, total: 100000 }) }
			)
		);

		expect(one.progress).toBe(100);
		expect(one.done).toBe('100,000 of 100,000 files');
		expect(one.now).toBe('Up to date');
		expect(one.when).toBe('');
	});

	it.each([
		['tasks run or wait', { outstanding: 916, running: 4 }],
		['files wait', { waiting: 3 }]
	])('never says up to date with nothing counted while %s', (_when, over) => {
		const row = { label: 'Fingerprint', types: ['fingerprint_file'], done: 0, total: 0 };
		const said = (more: object) => passes(page({ fingerprint: { ...row, ...more } }, {}))[0].done;
		expect(said(over)).toBe('');
		expect(said({ outstanding: 0, waiting: 0 })).toBe('Up to date');
	});

	it('says nothing under it while the server is counting the library', () => {
		/* The first read after a start: no count yet, so "Nothing waiting" would be a guess. */
		const [one] = passes(
			page({ generate: { label: 'Generate', types: ['thumbnail'], time_unknown: COUNTING } })
		);

		expect(one.done).toBe('');
		// Only Calculating in the cell, the reason on the row's own line: the cell's words do not
		// turn over between Calculating and its reasons.
		expect(one.when).toBe('Calculating');
		expect(one.pace).toBe(COUNTING);
	});

	it('says how much of the library has the work while a pass is part way through', () => {
		const [one] = passes(
			page(
				{
					identify: {
						label: 'Identify',
						types: ['face_scan'],
						done: 9000,
						total: 100000,
						running: 3
					}
				},
				{ face_scan: kind({ waiting: 91000, outstanding: 4, total: 100000 }) }
			)
		);

		expect(one.done).toBe('9,000 of 100,000 files');
		expect(Math.round(one.progress)).toBe(9);
		// The tasks running now, in the In progress chip's own word, never how many could.
		expect(one.now).toBe('3 in progress');
		expect(nowState(one.tone), 'drawn as the In progress chip').toBe('running');
	});

	it('says each kind of a two-kind pass in its own words, not one figure over both', () => {
		/* Identify is the faces pass AND the watermark read. */
		const [one] = passes(
			page(
				{
					identify: {
						label: 'Identify',
						types: ['face_scan', 'watermark_read'],
						done: 9000,
						total: 200000,
						parts: [
							{
								type: 'face_scan',
								caption: 'files looked at for faces',
								on: true,
								paused: false,
								done: 9000,
								total: 100000
							},
							{
								type: 'watermark_read',
								caption: 'files read for watermarks',
								on: true,
								paused: false,
								done: 0,
								total: 100000
							}
						]
					}
				},
				{ face_scan: kind({ waiting: 91000, outstanding: 4, total: 100000 }) }
			)
		);

		// One sub-row per kind: its name, and its count in the count column.
		expect(one.parts.map((part) => [part.label, part.count])).toEqual([
			['Files looked at for faces', '9,000 of 100,000 files'],
			['Files read for watermarks', '0 of 100,000 files']
		]);
		expect(Math.round(one.parts[0].progress)).toBe(9);
	});

	it('says a sub-task switched off is off, and carries what Run now presses and a pause', () => {
		/* Fingerprint with music fingerprints off: drawn, counted in nothing the pass says. */
		const [one] = passes(
			page({
				fingerprint: {
					label: 'Fingerprint',
					types: ['fingerprint_file', 'audio_fingerprint'],
					done: 94242,
					total: 94242,
					paused: true,
					runs: [{ task: 'generate', parts: ['fingerprints'] }],
					parts: [
						{
							type: 'fingerprint_file',
							caption: 'files fingerprinted',
							on: true,
							paused: true,
							done: 94242,
							total: 94242
						},
						{
							type: 'audio_fingerprint',
							caption: 'files with a music fingerprint',
							on: false,
							paused: false,
							done: 0,
							total: 15533
						}
					]
				}
			})
		);

		expect(one.parts.map((part) => [part.count, part.off, part.paused])).toEqual([
			['94,242 of 94,242 files', false, true],
			[`0 of 15,533 files \u00b7 ${SUB_TASK_OFF}`, true, false]
		]);
		expect(one.runs).toEqual([{ task: 'generate', parts: ['fingerprints'] }]);
		expect(one.paused).toBe(true);
	});

	it('draws its own bar and count beside its time left while it is in progress', () => {
		/* Identify of two kinds, running: the row itself shows motion, over the total its time
		   left is counted on, not only the sub-rows under the arrow. */
		const two = (outstanding: number) =>
			passes(
				page(
					{
						identify: {
							label: 'Identify',
							types: ['face_scan', 'watermark_read'],
							done: 9000,
							total: 9270,
							parts: [
								{
									type: 'face_scan',
									caption: 'faces',
									on: true,
									paused: false,
									done: 4500,
									total: 4635
								},
								{
									type: 'watermark_read',
									caption: 'marks',
									on: true,
									paused: false,
									done: 4500,
									total: 4635
								}
							]
						}
					},
					{ face_scan: kind({ waiting: 270, outstanding, total: 4635 }) }
				)
			)[0];
		expect([two(23).moving, two(23).done, two(23).parts.length]).toEqual([
			true,
			'9,000 of 9,270 files',
			2
		]);
		expect(two(0).moving).toBe(false);
		const markup = readFileSync('src/lib/jobs/ActivitySummary.svelte', 'utf8');
		expect(markup.match(/line\.pass\.parts\.length === 0 \|\| line\.pass\.moving/g)).toHaveLength(
			2
		);
	});

	it('draws one line for a pass of one counted kind, as before', () => {
		const [one] = passes(
			page(
				{
					identify: {
						label: 'Identify',
						types: ['face_scan'],
						done: 9000,
						total: 100000,
						parts: [
							{
								type: 'face_scan',
								caption: 'files looked at for faces',
								on: true,
								paused: false,
								done: 9000,
								total: 100000
							}
						]
					}
				},
				{ face_scan: kind({ waiting: 91000, outstanding: 4, total: 100000 }) }
			)
		);

		expect(one.parts).toEqual([]);
		expect(one.done).toBe('9,000 of 100,000 files');
	});

	it('says up to date, once, when the server says nothing is waiting', () => {
		/* The server's "Nothing waiting" is the time-left column's sentence. */
		const [one] = passes(
			page(
				{
					scan: {
						label: 'Scan',
						types: ['probe'],
						done: 100,
						total: 100,
						reason: UP_TO_DATE
					}
				},
				{ probe: kind({ waiting: 0, total: 100 }) }
			)
		);

		expect(one.now).toBe('Up to date');
		expect(one.when).toBe('');
	});

	it('says the files left and what starts them where no job is queued, never "queued"', () => {
		/* Files lack the work and nothing is queued for it: they run when the task's When says. */
		const lacking = (whens?: Record<string, string>) =>
			passes(
				page(
					{ identify: { label: 'Identify', types: ['face_scan'], done: 9000, total: 100000 } },
					{ face_scan: kind({ waiting: 91000, outstanding: 0, total: 100000 }) }
				),
				{ whens }
			)[0];

		expect(lacking().now).toBe('91,000 files left');
		expect(lacking({ identify: 'work' }).now).toBe('91,000 files left: runs as files are imported');
		expect(lacking({ identify: 'quiet' }).now).toBe('91,000 files left: runs during quiet hours');
		expect(lacking({ identify: 'press' }).now).toBe(
			'91,000 files left: runs when you press Run now'
		);
		expect(nowState(lacking({ identify: 'work' }).tone)).toBe('queued');
		// Nothing queued has no time left: what starts it is the Now column's.
		expect(lacking({ identify: 'work' }).when).toBe('');
	});

	it('reads the When of the task a pass runs as when it is no task of its own', () => {
		const [one] = passes(
			page(
				{
					fingerprint: {
						label: 'Fingerprint',
						runs: [{ task: 'generate', parts: ['fingerprints'] }],
						outstanding: 0,
						waiting: 48,
						done: 1,
						total: 49
					}
				},
				{}
			),
			{ whens: { generate: 'work' } }
		);
		expect(one.now).toBe('48 files left: runs as files are imported');
	});

	it('says the files that wait, each once, never the work of its parts added together', () => {
		/* Identify with 6,565 files left: 6,563 want faces and 6,565 want watermarks, 13,128 pieces
		   of work in all. All but seven start only when its task is run, so an import is promised
		   to those seven alone, and a press is named for the rest. */
		const said = (forTask: number, when?: string) =>
			passes(
				page(
					{
						identify: {
							label: 'Identify',
							outstanding: 0,
							waiting: 13_128,
							waiting_files: 6_565,
							waiting_for_task: forTask,
							done: 0,
							total: 6_565
						} as Partial<Family>
					},
					{}
				),
				{ whens: when ? { identify: when } : {} }
			)[0].now;
		expect(said(6_558, 'work')).toBe(
			'6,565 files left: 6,558 run when you press Run now, 7 as files are imported'
		);
		expect(said(6_558, 'quiet')).toBe(
			'6,565 files left: 6,558 run when you press Run now, 7 during quiet hours'
		);
		expect(said(1, 'work')).toBe(
			'6,565 files left: 1 runs when you press Run now, 6,564 as files are imported'
		);
		expect(said(6_558, 'press')).toBe('6,565 files left: runs when you press Run now');
		expect(said(6_558)).toBe('6,565 files left');
	});

	it('says files only a press starts as the state, the same from either count of them', () => {
		/* Smart Search with 47 files nothing is queued or on its way for: they start only when its
		   task is run, so the pass has nothing to start by itself. */
		const rest = (waiting: number, forTask: number, outstanding = 0, when = 'press') =>
			passes(
				page(
					{
						semantic: {
							label: 'Smart Search',
							task: 'smart-search',
							outstanding,
							waiting,
							waiting_for_task: forTask,
							done: 228_523,
							total: 228_570
						} as Partial<Family>
					},
					{}
				),
				{ whens: { 'smart-search': when } }
			)[0];

		/* Not up to date: the files wait, and the press is what for. Said in the Status column, the
		   way the row says it when the families read hasn't counted them as the press's yet. */
		const resting = rest(47, 47);
		expect([resting.now, nowState(resting.tone), resting.when]).toEqual([
			'47 files left: runs when you press Run now',
			'queued',
			''
		]);
		const uncounted = passes(
			page(
				{
					semantic: {
						label: 'Smart Search',
						outstanding: 0,
						waiting: 47,
						waiting_for_task: 0,
						done: 228_523,
						total: 228_570
					} as Partial<Family>
				},
				{}
			),
			{ whens: { semantic: 'press' } }
		)[0];
		expect([uncounted.now, uncounted.tone, uncounted.when]).toEqual([
			resting.now,
			resting.tone,
			resting.when
		]);
		// Files on their way (being imported) still start by themselves: the state says so of them.
		expect(rest(83, 47, 0, 'work').now).toBe(
			'83 files left: 47 run when you press Run now, 36 as files are imported'
		);
		// Work queued or running is in progress, whatever of it waits for its task.
		expect(rest(94, 6, 88).now).toBe('In progress');
		expect(rest(6, 6, 3).when).not.toMatch(/waiting|Nothing/);
		expect(rest(0, 0).when).toBe('');
		/* The run's own task between two batches of its files: the pass's files have nothing
		   queued, and the row still says the run, not the files it hasn't reached. */
		const between = passes(
			page(
				{
					semantic: {
						label: 'Smart Search',
						outstanding: 0,
						running: 1,
						waiting: 47,
						waiting_for_task: 47,
						done: 228_523,
						total: 228_570
					} as Partial<Family>
				},
				{}
			),
			{ whens: { semantic: 'press' } }
		)[0];
		expect([between.now, nowState(between.tone), between.moving]).toEqual([
			'In progress',
			'running',
			true
		]);
	});

	it.each(['work', 'quiet', 'mixed', undefined, 'press'])(
		'says a press starts the files nothing is queued for, whatever the When: %s',
		(when) => {
			/* Never that they run as files are imported: nothing on its way is about them. */
			const said = '47 files left: runs when you press Run now';
			const [one] = passes(
				page(
					{
						identify: {
							label: 'Identify',
							task: 'identify',
							outstanding: 0,
							waiting: 47,
							waiting_for_task: 47,
							done: 53,
							total: 100
						} as Partial<Family>
					},
					{}
				),
				{ whens: when ? { identify: when } : {} }
			);
			expect([one.now, one.tone, one.when]).toEqual([said, 'plain', '']);
		}
	);

	it('says no When for a pass of two tasks that run at different times', () => {
		const said = (generate: string, music: string) =>
			passes(
				page(
					{
						fingerprint: {
							label: 'Fingerprint',
							runs: [
								{ task: 'generate', parts: ['fingerprints'] },
								{ task: 'music', parts: null }
							],
							outstanding: 0,
							waiting: 48,
							waiting_for_task: 48,
							done: 1,
							total: 49
						} as Partial<Family>
					},
					{}
				),
				{ whens: { generate, music } }
			)[0].now;
		// Both of them run on a press, whenever else each does.
		expect(said('press', 'work')).toBe('48 files left: runs when you press Run now');
		expect(said('press', 'press')).toBe('48 files left: runs when you press Run now');
	});

	it('draws a paused pass with nothing waiting as held, never with the tick of up to date', () => {
		const one = passes(
			page(
				{
					generate: {
						label: 'Generate',
						outstanding: 0,
						waiting: 0,
						done: 10,
						total: 10,
						reason: 'Paused.',
						paused: true
					}
				},
				{}
			)
		)[0];
		expect([one.now, nowState(one.tone)]).toEqual(['Paused', 'blocked']);
	});

	it('says a pass up to date and, beside it, the files its products left out', () => {
		const done = (leftOut: Record<string, number>) =>
			passes(
				page(
					{ identify: { label: 'Identify', outstanding: 0, waiting: 0, done: 10, total: 10 } },
					{}
				),
				{ leftOut }
			)[0];
		const one = done({ faces: 1, watermarks: 0, meaning: 4 });
		expect([one.now, one.leftOut, one.leftOutOf]).toEqual(['Up to date', 1, ['faces']]);
		expect(nowState(one.tone)).toBe('done');
		expect([
			done({ faces: 2, watermarks: 1 }).now,
			done({ faces: 2, watermarks: 1 }).leftOut
		]).toEqual(['Up to date', 3]);
		expect(done({}).now).toBe('Up to date');
	});

	it('takes the running count the server attributed rather than summing its own types', () => {
		/* A Build filtered to Smart Search runs as Identify's task type; summed by type, Identify
		   would read as running and Smart Search "Not started" while its own run was going. */
		const [one] = passes(
			page(
				{
					semantic: {
						label: 'Smart Search',
						types: ['semantic_describe'],
						done: 18262,
						total: 100000,
						at_once: 1,
						waiting_for: [],
						outstanding: 12,
						waiting: 83000
					}
				},
				{ semantic_describe: kind({ waiting: 83000, outstanding: 0, total: 100000 }) }
			)
		);

		expect(one.now).toBe('In progress');
	});

	it('never reports more done than the library holds', () => {
		const [one] = passes(
			page({ scan: { label: 'Scan', types: ['probe'], done: 500, total: 100 } }, {})
		);

		expect(one.done).toBe('100 of 100 files');
	});
});

describe('the estimate, as a range in words', () => {
	const priced = (over: Partial<Family>) =>
		passes(
			page(
				{
					identify: {
						label: 'Identify',
						types: ['face_scan'],
						done: 9000,
						total: 100000,
						...over
					}
				},
				{ face_scan: kind({ waiting: 91000, outstanding: 4, total: 100000 }) }
			)
		)[0];

	it('quotes both ends of what the server measured', () => {
		expect(priced({ quick_seconds: 64800, slow_seconds: 93600 }).when).toBe('About 18 to 27 hours');
	});

	it('says the band the server sends as a range, and that eco mode slows it', () => {
		const band = { quick_seconds: Math.round(43200 / 1.3), slow_seconds: Math.round(43200 * 1.3) };
		expect(priced(band).when).toBe('About 9 to 18 hours');
		const drawn = page(
			{ identify: { label: 'Identify', types: ['face_scan'], ...band } },
			{
				face_scan: kind({ waiting: 91000, outstanding: 4, total: 100000 })
			}
		);
		const eco = { ...drawn, stepping_back: true };
		expect(passes(eco)[0].when).toBe('About 9 to 18 hours, slower in eco mode');
		expect(passes({ ...eco, turbo_mode: true })[0].when).toBe('About 9 to 18 hours');
		expect(stageTime(eco, ['faces'])).toBe('about 9 to 18 hours, slower in eco mode');
		expect(sayLeft(stageTime(eco, ['faces']) ?? '')).toBe(
			'About 9 to 18 hours left, slower in eco mode'
		);
		expect(sayLeft('about 12 hours')).toBe('About 12 hours left');
	});

	it('says under a minute, and nothing once no work is left', () => {
		const short = { quick_seconds: 2, slow_seconds: 40 };
		expect(priced(short).when).toBe('Under a minute');
		expect(priced({ ...short, outstanding: 0, waiting: 0 }).when).toBe('');
		expect(priced({ quick_seconds: 60, slow_seconds: 200 }).when).toBe('Under 5 minutes');
	});

	it('says the total is not known while a folder waits to be counted, never a floor', () => {
		const unknown = COUNTING;
		const row = priced({ quick_seconds: null, slow_seconds: null, time_unknown: unknown });
		expect([row.when, row.pace]).toEqual(['Calculating', unknown]);
		expect(row.now).toBe('In progress');
	});

	it('does not call a pass up to date while files may still be coming to it', () => {
		const unknown = COUNTING;
		const [row] = passes(page({ generate: { label: 'Generate', time_unknown: unknown } }));
		// Nor queued: how many files it has left is what is being counted, and no job is there.
		expect([row.now, row.when, row.pace]).toEqual(['Calculating', 'Calculating', unknown]);
		const [said] = passes(page({ semantic: { reason: UP_TO_DATE, time_unknown: unknown } }));
		expect([said.now, said.tone]).toEqual(['Calculating', 'plain']);
	});

	it('says a time as a range, or why there is none yet', () => {
		const range = { quick_seconds: 6 * 3600, slow_seconds: 8 * 3600 };
		expect(priced(range).when.toLowerCase()).not.toContain('at least');
		const unknown = COUNTING;
		expect(priced({ ...range, time_unknown: unknown }).when).toBe('Calculating');
	});

	it('says Calculating while measuring, with no clock, whatever the reads between', () => {
		const measuring = (time_unknown: string | null) =>
			passes(
				page({
					identify: { label: 'Identify', outstanding: 3, waiting: 10, time_unknown }
				})
			)[0].when;
		expect(measuring('Measuring.')).toBe('Calculating');
		/* The long sentence on the row's own line: in the narrow column it stood five lines tall. */
		expect(measuring(CALCULATING_FIRST_FILES)).toBe('Calculating');
		const [first] = passes(
			page({
				identify: {
					label: 'Identify',
					outstanding: 3,
					waiting: 10,
					time_unknown: CALCULATING_FIRST_FILES
				}
			})
		);
		expect(first.pace).toBe(CALCULATING_FIRST_FILES);
		expect(measuring(null)).not.toMatch(/\d:\d\d/);
	});

	it('keeps what sets the pace out of the time left, on a line of its own', () => {
		const pace = 'Reading is limited by the network share that holds Films.';
		const [pass] = passes(
			page({
				identify: {
					label: 'Identify',
					outstanding: 3,
					waiting: 10,
					quick_seconds: 64800,
					slow_seconds: 93600,
					pace
				}
			})
		);
		expect(pass.when).toBe('About 18 to 27 hours');
		expect(pass.pace).toBe(pace);
	});

	it('says no time for a pass waiting with nothing of its own running', () => {
		const words = 'Waiting for Generate.';
		const [pass] = passes(
			page({ identify: { label: 'Identify', outstanding: 0, waiting: 10, reason: words } })
		);
		expect(pass.when).not.toMatch(/Calculating|\d/);
	});

	it("says what waits for its task beside the arriving files' time, never in its cell", () => {
		const for_task = '2,691 more wait until their own task runs.';
		const said = (range: number | null) => {
			const row = priced({ quick_seconds: range, slow_seconds: range, for_task });
			return [row.when, row.aside, row.pace];
		};
		expect(said(65)).toEqual(['Under 5 minutes', for_task, null]);
		expect(said(null)).toEqual(['Calculating', for_task, NOT_ENOUGH]);
	});

	it('says it is calculating rather than guessing from too small a sample', () => {
		/* The number is not the single newest run of the family with no minimum sample: a run of
		   ONE arriving file would set the price of a hundred thousand, and an unchanging backlog
		   would read days apart from one hour to the next. A range or Calculating, nothing else. */
		expect(priced({ quick_seconds: null, slow_seconds: null }).when).toBe('Calculating');
		expect(priced({ quick_seconds: null, slow_seconds: null }).pace).toBe(NOT_ENOUGH);
		expect(NOT_ENOUGH).toBe(CALCULATING_FIRST_FILES);
	});
});

describe('a pass whose last run failed', () => {
	const why = "A folder stopped answering partway through the scan. Scan it again once it's back.";
	const scan = (over: Partial<Family>) =>
		passes(
			page({
				scan: {
					label: 'Scan',
					reason: UP_TO_DATE,
					done: 10,
					total: 10,
					failed: 2,
					last_error: why,
					...over
				}
			})
		)[0];

	it('says so on its own row with why, never up to date', () => {
		expect([scan({}).now, scan({}).tone, scan({}).why]).toEqual(['2 runs failed', 'warn', why]);
	});

	it('says the later run while one is going', () => {
		expect([scan({ outstanding: 1 }).now, scan({ outstanding: 1 }).why]).toEqual([
			'In progress',
			null
		]);
	});

	it('is up to date once no failure stands', () => {
		const row = scan({ failed: 0, last_error: null });
		expect([row.now, row.tone, row.why]).toEqual(['Up to date', 'good', null]);
	});
});

describe('a pass whose work cannot run', () => {
	const library = () =>
		page(
			{
				identify: {
					label: 'Identify',
					types: ['face_scan'],
					quick_seconds: 64800,
					slow_seconds: 93600,
					done: 9000,
					total: 100000
				},
				semantic: { label: 'Smart Search', types: ['semantic_describe'], total: 100000 }
			},
			{ face_scan: kind({ waiting: 92169 }), semantic_describe: kind({ waiting: 83817 }) }
		);

	const held = (over: Record<string, Partial<Family>>) => {
		const built = library();
		for (const [key, one] of Object.entries(over)) {
			built.families = { ...built.families, [key]: { ...built.families![key], ...one } };
		}
		return built;
	};

	it('says what it is waiting for instead of a time it will never take', () => {
		/* The ledger's pace has memory, so a pass that cannot start still has one: "Identify, 14
		   days, 91,000 to do" would be said with the card's runtime not installed, every scan failing. */
		const [identify, meaning] = passes(
			held({
				identify: { ready: false, problem: 'The graphics card runtime is not installed.' },
				semantic: { ready: false, problem: null }
			})
		);

		expect(identify.aside).toBe('The graphics card runtime is not installed.');
		expect(meaning.aside).toBe(WAITING_FOR_RUNTIME);
		expect([identify.when, meaning.when]).toEqual(['', '']);
		expect(identify.now).toBe('Blocked');
		expect(identify.allowed).toBe(false);
	});

	it('says a pass is switched off before it says anything about a runtime', () => {
		/* Somebody who turned a pass off is owed that answer, not a sentence about model files. */
		const [identify] = passes(
			held({ identify: { on: false, ready: false, problem: 'No runtime.' } })
		);

		expect(identify.now).toBe('Turned off');
		expect(identify.when).toBe('Turn on in Import tasks');
		expect(identify.settingLink, 'the way back on is a pointer, not a sentence').toBe(true);
		expect(identify.allowed).toBe(false);
	});

	it('says the night window in the server sentence and still prices the work', () => {
		const [identify] = passes(held({ identify: { reason: 'Waiting for quiet hours.' } }));

		expect(identify.now).toBe('Waiting for quiet hours');
		expect(identify.tone).toBe('warn');
		// The estimate is still worth reading: it is what somebody deciding to wait needs.
		expect(identify.when).toBe('About 18 to 27 hours');
	});

	it('says a pass whose queued work waits for quiet hours is waiting, not running', () => {
		/* Generate set to "In quiet hours" and a file arriving in the afternoon: three jobs
		   queued, none running, and the bar must not read as running in the running colour. */
		const [identify] = passes(
			held({ identify: { outstanding: 3, waiting: 3, reason: 'Waiting for quiet hours.' } })
		);

		expect(identify.now).toBe('Waiting for quiet hours');
		expect(identify.tone).toBe('warn');
	});

	it('leaves a pass alone when the server says nothing about it', () => {
		const [identify] = passes(held({ identify: { outstanding: 4 } }));

		expect(identify.when).toBe('About 18 to 27 hours');
		expect(identify.allowed).toBe(true);
	});
});

/* Nothing is started from Activity: each bar links to the row on Tasks where its work is run, and
 * which row is the server's answer (`task` on the wire), never a map kept here. */
describe('where a pass is run', () => {
	it('names the task the server sent', () => {
		const [scan] = passes(page({ scan: { label: 'Scan', types: ['probe'], task: 'scan' } }, {}));

		expect(scan.task).toBe('scan');
	});

	it('names none for a pass that is more than one task', () => {
		const [identify] = passes(page({ identify: { label: 'Identify', types: ['face_scan'] } }, {}));

		expect(identify.task, 'Identify is Faces and Watermarks, so no one row').toBe(null);
	});
});

describe('a stage on Tasks', () => {
	const IDENTIFY = ['faces', 'meaning', 'watermarks'];

	it("says the range Activity's rows state, the last of its passes to end", () => {
		const drawn = page({
			identify: { outstanding: 33, waiting: 33, quick_seconds: 16, slow_seconds: 35 },
			semantic: { outstanding: 0, waiting: 0 }
		});
		expect(stageTime(drawn, IDENTIFY)).toBe('under a minute');
		const both = page({
			identify: { outstanding: 0, waiting: 9, quick_seconds: 600, slow_seconds: 900 },
			semantic: { outstanding: 0, waiting: 9, quick_seconds: 300, slow_seconds: 1800 }
		});
		expect(stageTime(both, IDENTIFY)).toBe('about 10 to 30 minutes');
	});

	it("says Calculating, or the pass's own words, while one of its passes cannot state a range", () => {
		const drawn = page({
			identify: { outstanding: 5, waiting: 5, quick_seconds: 16, slow_seconds: 35 },
			semantic: { outstanding: 5, waiting: 5, time_unknown: 'Measuring.' }
		});
		expect(stageTime(drawn, IDENTIFY)).toBe('Calculating');
		const counting = page({ identify: { outstanding: 0, waiting: 5, time_unknown: COUNTING } });
		expect(stageTime(counting, IDENTIFY)).toBe(COUNTING);
		expect(stageTime(page({ identify: { outstanding: 0, waiting: 5 } }), IDENTIFY)).toBe(
			CALCULATING_FIRST_FILES
		);
		/* Stopped: Activity's own words for the row, never a time or a second word for it. */
		const stopped = page({
			identify: { outstanding: 5, waiting: 5, time_unknown: 'Waiting for other work.' }
		});
		expect(stageTime(stopped, IDENTIFY)).toBe('Waiting for other work.');
	});

	const range = { quick_seconds: 600, slow_seconds: 900 };
	const held = { paused: true, reason: 'Paused.' };
	const busy = { outstanding: 678, waiting: 678 };
	const none = { outstanding: 0, waiting: 0 };
	const files = { outstanding: 0, waiting: 5 };

	it.each([
		['a pass with work queued', { identify: { ...held, ...busy } }, 'Paused'],
		['a pass with files waiting and no run', { identify: { ...held, ...files } }, 'Paused'],
		['its last task still finishing', { identify: { ...held, ...busy, running: 1 } }, 'Paused'],
		[
			'a pass sent with a time all the same',
			{ identify: { ...held, ...busy, ...range } },
			'Paused'
		],
		[
			'every pass, with no work',
			{ identify: { ...held, ...none }, semantic: { ...held, ...none } },
			null
		],
		[
			'one pass while another works',
			{ identify: { ...held, ...busy }, semantic: { ...busy, ...range } },
			'about 10 to 15 minutes'
		],
		[
			'one pass with no work, the other idle',
			{ identify: { ...held, ...none }, semantic: none },
			null
		]
	] as const)('counts down to nothing while paused: %s', (_what, families, time) => {
		const drawn = page(families);
		expect(stageTime(drawn, IDENTIFY)).toBe(time);
		// Eco mode slows a time and says nothing where there is none.
		if (time === 'Paused')
			expect(stageTime({ ...drawn, stepping_back: true }, IDENTIFY)).toBe('Paused');
	});

	it("draws a paused pass's row Paused with no time", () => {
		const [identify] = passes(page({ identify: { ...held, ...busy } }));
		expect(identify.now).toBe('Paused');
		expect(identify.when).toBe('');
	});

	it('says nothing before the page is read or while none of its passes has work', () => {
		expect(stageTime(null, IDENTIFY)).toBeNull();
		expect(stageTime(page({ identify: { outstanding: 0, waiting: 0 } }), IDENTIFY)).toBeNull();
	});
});

describe('the housekeeping', () => {
	const chore = (over: Partial<NonNullable<JobsPage['housekeeping']>[number]> = {}) => ({
		job_type: 'transcode',
		label: 'Video conversions',
		running: 0,
		outstanding: 0,
		failed: 0,
		quick_seconds: null,
		slow_seconds: null,
		last_started_at: null,
		last_seconds: null,
		last_state: null,
		last_error: null,
		last_job: null,
		task: null,
		reason: null,
		later: null,
		...over
	});

	it('draws the work that is not a pass as well', () => {
		/* THE HOUSEKEEPING IS ON THE SCREEN, beside the five long passes: a folder pass that
		   never succeeds and a duplicate sweep can take most of a machine's job time, and the
		   screen that answers "what is Sift doing" must say so. */
		const drawn = chores(
			{
				...page({}, {}),
				housekeeping: [chore({ failed: 3, last_started_at: 900, last_state: 'failed' })]
			},
			1000
		);

		expect(drawn).toHaveLength(1);
		expect(drawn[0].title).toBe('Video conversions');
		expect(drawn[0].now).toBe('3 runs failed');
		expect(drawn[0].tone).toBe('warn');
		expect(drawn[0].last).toBe('2 minutes ago, failed');
	});

	it('says Calculating for a waiting chore with no range, never "Not enough"', () => {
		const drawn = chores({ ...page({}, {}), housekeeping: [chore({ outstanding: 2 })] }, 0);
		expect(drawn[0].when).toBe(NOT_ENOUGH);
	});

	it('says when a chore last ran and how long it took', () => {
		const drawn = chores(
			{
				...page({}, {}),
				housekeeping: [
					chore({
						job_type: 'dedup_scan',
						label: 'Near duplicates',
						last_started_at: 0,
						last_seconds: 180,
						last_state: 'done',
						task: 'duplicates'
					})
				]
			},
			3 * 60 * 60
		);

		expect(drawn[0].now).toBe('Up to date');
		expect(drawn[0].last).toBe('3 hours ago, 3 min');
		expect(drawn[0].task, 'the row on Tasks it links to').toBe('duplicates');
	});

	it('starts a last run with a capital, as Never and Started beside it do', () => {
		// A local NOON as now: the words past a day are CALENDAR days in the reader's zone, so a
		// base at the epoch (00:16 UTC) would put 26 hours back on a different day in one zone and
		// not another, and two machines in different zones would disagree.
		const noon = new Date(2026, 0, 15, 12, 0, 0).getTime() / 1000;
		const at = (last_started_at: number, last_state: string) =>
			chores(
				{
					...page({}, {}),
					housekeeping: [chore({ last_started_at, last_seconds: 20, last_state })]
				},
				noon
			)[0].last;

		expect(at(noon, 'done')).toBe('Just now, under a minute');
		expect(at(noon - 26 * 60 * 60, 'failed')).toBe('Yesterday, failed');
	});

	/* "Yesterday, failed" alone says nothing of what failed or where to look. */
	it('carries why the last run failed, and nothing for a run that did not', () => {
		const why = (last_state: string, last_error: string | null) =>
			chores(
				{
					...page({}, {}),
					housekeeping: [chore({ last_started_at: 900, last_state, last_error })]
				},
				1000
			)[0].why;

		expect(why('failed', 'Invalid data found when processing input')).toBe(
			'Invalid data found when processing input'
		);
		expect(why('done', 'left over from an earlier try')).toBeNull();
		expect(why('failed', null)).toBeNull();
	});

	it.each([
		['with nothing waiting', {}],
		['with a run waiting, and no time', { outstanding: 1 }],
		['with its last run failed', { failed: 1, last_state: 'failed' }]
	])('says a chore is paused %s', (_what, over) => {
		const housekeeping = [chore({ reason: 'Paused.', ...over })];
		const [drawn] = chores({ ...page({}, {}), housekeeping }, 1000);
		expect(drawn.now).toBe('Paused');
		expect(drawn.when).toBe('');
	});

	it('says a chore is waiting for quiet hours when the server says so, as a held pass does', () => {
		/* Find duplicate files set to "In quiet hours": the sweep a new file queued must read as
		   waiting for quiet hours in the afternoon, not "Waiting, about 1 to 2 min", under
		   Generate held the same way and saying so. */
		const held = chores(
			{
				...page({}, {}),
				housekeeping: [
					chore({
						job_type: 'dedup_scan',
						label: 'Near duplicates',
						outstanding: 1,
						reason: 'Waiting for quiet hours.'
					})
				]
			},
			1000
		);
		expect(held[0].now).toBe('Waiting for quiet hours');
		expect(held[0].tone).toBe('warn');

		const going = chores(
			{
				...page({}, {}),
				housekeeping: [chore({ outstanding: 1, running: 1, reason: 'Waiting for quiet hours.' })]
			},
			1000
		);
		expect(going[0].now, 'running is in progress, whatever the sentence').toBe('In progress');
		expect(nowState(going[0].tone)).toBe('running');
		const several = chores(
			{ ...page({}, {}), housekeeping: [chore({ outstanding: 3, running: 2 })] },
			1000
		);
		expect(several[0].now).toBe('2 in progress');
		const plain = chores({ ...page({}, {}), housekeeping: [chore({ outstanding: 1 })] }, 1000);
		expect(plain[0].now).toBe('Queued');
	});

	it("says a running swap is waiting for them rather than a time, then its own rate's time", () => {
		/* A swap's line must not say "about 3 minutes" before anybody has joined, a time taken
		   from the swaps before it. */
		const swaps = (over: Partial<NonNullable<JobsPage['housekeeping']>[number]>) =>
			chores(
				{
					...page({}, {}),
					housekeeping: [
						chore({ job_type: 'swap_session', label: 'Swaps', outstanding: 1, running: 1, ...over })
					]
				},
				1000
			)[0];
		const waiting = swaps({ reason: 'Waiting for the other person' });
		expect(waiting.when).toBe('Waiting for the other person');
		expect(waiting.now).toBe('In progress');
		const moving = swaps({ quick_seconds: 120, slow_seconds: 120 });
		expect(moving.when).not.toBe('Waiting for the other person');
		expect(moving.when).toBe('Under 5 minutes');
	});

	it('says under a minute for a chore as for a pass, and nothing once no work is left', () => {
		const when = (outstanding: number) =>
			chores(
				{
					...page({}, {}),
					housekeeping: [chore({ outstanding, quick_seconds: 5, slow_seconds: 9 })]
				},
				1000
			)[0].when;
		expect(when(1)).toBe('Under a minute');
		expect(when(0)).toBe('');
	});

	it('says never for a chore with no record of a run', () => {
		const drawn = chores({ ...page({}, {}), housekeeping: [chore()] }, 1000);

		expect(drawn[0].last).toBe('Never');
		expect(drawn[0].when).toBe('');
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
