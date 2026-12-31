// SPDX-License-Identifier: AGPL-3.0-or-later
/* The table of tasks: each once, its state in a word, its figures from its own record. */
import { describe, expect, it } from 'vitest';

import type { JobsPage } from './family';
import { tableOf, toRun, whatIsOff, type TaskRow } from './task-table';
import { choreOf, held, later, noEnd, passOf, range, record } from './testing-records';
import { FAMILIES, NOW, queuePage, TASKS, taskOf } from './testing-tasks';
import type { TaskRecord } from './standing';

const every = (page: JobsPage | null = queuePage(), tasks = TASKS) =>
	tableOf(page, tasks, NOW).flatMap((one) => one.rows);
const row = (id: string, page?: JobsPage | null, tasks = TASKS): TaskRow =>
	every(page, tasks).find((one) => one.id === id)!;

/** The page with one pass's record changed. */
const withPass = (key: string, standing: TaskRecord): JobsPage =>
	queuePage({ families: { ...FAMILIES, [key]: { ...FAMILIES[key], record: standing } } });
const scan = (standing: TaskRecord) => row('scan', withPass('scan', standing));
const chore = (standing: TaskRecord) =>
	row(
		'duplicates',
		queuePage({ housekeeping: [choreOf('dedup_scan', 'x', standing, 'duplicates')] })
	);

describe('which rows there are', () => {
	it('names every task once, a stage of several with each under it', () => {
		const [stages, others] = tableOf(queuePage(), TASKS, NOW);
		expect(stages.rows.map((one) => one.title)).toEqual([
			...['Scan', 'Generate', 'Fingerprint', 'Identify']
		]);
		expect(others.rows.map((one) => one.title)).toEqual([
			...['Find duplicate files', 'Automatic backup', 'Generate music fingerprints'],
			...['Name Songs with AcoustID', 'Downloads']
		]);
		expect(row('identify').parts.map((one) => one.title)).toEqual([
			...['Identify faces', 'Describe files for Smart Search']
		]);
		expect(row('generate').parts.map((one) => one.title)).toEqual([
			...['Files with a thumbnail', 'Files with a hover preview']
		]);
	});

	it('draws a row for every task before the queue is read, with nothing claimed of it', () => {
		const waiting = row('scan', null);
		expect(waiting).toMatchObject({ chip: null, count: null, going: false, ready: false });
		expect(row('generate', null).title).toBe('Generate');
	});

	it('gives every task its sentence, its When and what its presses name', () => {
		expect(row('generate')).toMatchObject({
			...{ help: 'all about Generate', when: 'As files are imported' },
			...{ which: [{ family: 'generate' }, { type: 'fingerprint_file' }] },
			run: { task: 'generate', parts: null }
		});
		expect(row('fingerprint').run).toEqual({ task: 'generate', parts: ['fingerprints'] });
		expect(row('fingerprint').help).toContain('fingerprint of each new file');
		expect(row('identify').which).toEqual([{ family: 'identify' }, { family: 'semantic' }]);
		expect(row('music').which).toEqual([{ type: 'audio_fingerprint' }]);
		expect(row('music-lookup').which).toEqual([{ type: 'walk' }, { type: 'look_up' }]);
		expect(row('download')).toMatchObject({ run: null, task: null, which: [{ type: 'download' }] });
		const mixed = [taskOf('scan', 'Scan', { when: 'mixed' })];
		expect(row('scan', null, mixed).when).toBe('Mixed');
	});
});

describe('a pass that is two tasks', () => {
	const refused = { fingerprints: 6, music: 2 };
	const page = withPass('fingerprint', record({ refused, done: 45, total: 45 }));

	it("says of each task its own files alone, and lists none of the other's under it", () => {
		expect(row('fingerprint', page)).toMatchObject({ parts: [], refused: { fingerprints: 6 } });
		expect(row('music', page)).toMatchObject({ parts: [], refused: { music: 2 } });
	});

	it('never says Turned off of work that only waits for a press', () => {
		const words = every(page).flatMap((one) => one.parts.map((part) => part.chip?.word));
		expect(words).not.toContain('Turned off');
	});
});

describe('while every task is paused', () => {
	const page = queuePage({
		families: {
			...FAMILIES,
			fingerprint: {
				...FAMILIES.fingerprint,
				record: { ...held('paused'), refused: { fingerprints: 6 }, done: 50, total: 50 }
			}
		}
	});

	it('is Paused, whatever its files came to, and Run all starts none of it', () => {
		for (const id of ['fingerprint', 'music'])
			expect(row(id, page)).toMatchObject({
				...{ chip: { state: 'paused', word: 'Paused' }, paused: true, ready: false },
				...{ unmade: false, opens: false }
			});
		const { rows } = toRun(tableOf(page, TASKS, NOW));
		expect(rows.map((one) => one.id)).not.toContain('music');
	});
});

describe('the state of a row', () => {
	it.each([
		['working', record({ state: 'working', running: 3 }), 'running', 'In progress'],
		['queued', record({ state: 'due', waiting: 1 }), 'queued', 'Queued'],
		['scheduled', later('schedule'), 'queued', 'Scheduled'],
		['held for quiet hours', held('quiet_hours'), 'queued', 'Scheduled'],
		['waiting for the library', later('settling'), 'queued', 'Waiting for changes'],
		['put off', later('put_off'), 'queued', 'Put off'],
		['paused', held('paused'), 'paused', 'Paused'],
		['pausing', { ...held('paused'), running: 1 }, 'paused', 'Pausing'],
		['held by the benchmark', held('benchmark'), 'paused', 'Paused'],
		['held by the database check', held('database_check'), 'paused', 'Paused'],
		['with no room', held('no_room', { room: '5 GB' }), 'blocked', 'Blocked'],
		['waiting for the password', held('password'), 'blocked', 'Blocked'],
		['behind other tasks', held('other_tasks', { tasks: ['Scan'] }), 'queued', 'Queued'],
		['not able to run', record({ state: 'cannot_run' }), 'blocked', 'Blocked'],
		['off', record({ state: 'off' }), 'queued', 'Turned off'],
		['at rest', record({ done: 5, total: 5 }), 'done', 'Up to date'],
		[
			'at rest with files left',
			record({ left: { coming: 3 }, total: 3 }),
			'queued',
			'3 files left'
		],
		['still counted', record({ ends: noEnd('counting') }), 'queued', 'Calculating']
	] as const)('is one chip of a word or two: %s', (_name, standing, state, word) => {
		expect(scan(standing as TaskRecord).chip).toEqual({ state, word });
	});

	it('is Up to date with files it could not make something for, and opens by itself', () => {
		const made = record({ refused: { thumbnails: 12 }, done: 50, total: 50 });
		const files = row('generate', withPass('generate', made));
		expect(files).toMatchObject({
			...{ chip: { state: 'done', word: 'Up to date' }, unmade: true, opens: true },
			...{ refused: { thumbnails: 12 }, ready: false }
		});
		expect(files.parts.map((one) => [one.unmade, one.refused])).toEqual([
			...[
				[true, { thumbnails: 12 }],
				[false, {}]
			]
		]);
		// Some are left all the same: the state says how many, and Run now takes them.
		const left = { ...made, total: 53, left: { queued: 0, coming: 0, on_request: 3 } };
		expect(row('generate', withPass('generate', left))).toMatchObject({
			...{ chip: { word: '3 files left' }, unmade: true, ready: true }
		});
	});

	it('is Failed where a run of it failed, whatever its files came to, and opens by itself', () => {
		const run = { runs: 1, why: 'No room', retry_helps: true };
		const both = record({ refused: { thumbnails: 12 }, failed: run, done: 50, total: 50 });
		expect(row('generate', withPass('generate', both))).toMatchObject({
			...{ chip: { state: 'failed', word: 'Failed' }, unmade: true, opens: true }
		});
		const runs = chore(record({ failed: { runs: 2, why: 'No room', retry_helps: true } }));
		expect(runs).toMatchObject({ chip: { word: 'Failed' }, failedRuns: 2, reasons: ['No room.'] });
		// Under way again, it says so: what failed is in the opened row.
		expect(scan(record({ state: 'working', refused: { thumbnails: 12 } })).chip?.word).toBe(
			'In progress'
		);
		expect(scan(held('no_room')).opens).toBe(true);
		expect(scan(record()).opens).toBe(false);
	});

	it("is Turned off by the feature's switch, and by nothing else", () => {
		expect(row('music-lookup')).toMatchObject({
			...{ chip: { word: 'Turned off' }, run: null, opens: false }
		});
		// Only a press starts it, which is not off: it has its files left, and its press.
		expect(row('music')).toMatchObject({
			chip: { word: '12 files left' },
			count: { said: '0 of 12 files' },
			run: { task: 'music', parts: null },
			ready: true
		});
	});

	it('is Turned off of a stage whose every part is, and not blocked by what they lack', () => {
		const off = { key: 'x', section: 'Faces' };
		const tasks = TASKS.map((one) =>
			['faces', 'smart-search'].includes(one.id) ? { ...one, off } : one
		);
		const stage = row('identify', queuePage(), tasks);
		expect(stage).toMatchObject({ chip: { word: 'Turned off' }, opens: false, run: null });
		expect(whatIsOff(stage).map((one) => one.id)).toEqual(['faces', 'smart-search']);
		expect(whatIsOff(row('scan'))).toEqual([]);
	});

	it('of a stage that is several passes is the first any of them is in, counted by the slowest', () => {
		const stage = row('identify');
		expect(stage.chip?.word).toBe('Blocked');
		expect(stage.count?.said).toBe('0 of 50 files');
		expect(stage.reasons).toEqual(['Download the models first.']);
		const working = withPass('identify', record({ state: 'working', running: 1, total: 50 }));
		expect(row('identify', working).chip?.word).toBe('In progress');
	});
});

describe('a stage whose tasks wait for the recognition models', () => {
	const MISSING =
		"The recognition models haven't been downloaded yet. This will run as soon as they are downloaded.";
	const left = { queued: 6, coming: 0, on_request: 0 };
	const lacking = record({
		...{ state: 'cannot_run', problem: MISSING, lacks: 'faces', parked: 6, left, total: 6 }
	});
	const described = record({ parked: 6, done: 90, total: 90 });
	const stage = (semantic: TaskRecord) =>
		row(
			'identify',
			queuePage({
				families: {
					...FAMILIES,
					identify: passOf('Identify', lacking, { types: ['identify_file', 'face_scan'] }),
					semantic: passOf('Describe', semantic, { types: ['semantic_describe'] })
				}
			})
		);

	it('is Blocked with why, counts down to nothing, and can still be paused or canceled', () => {
		const blocked = stage(described);
		expect(blocked).toMatchObject({
			...{ chip: { state: 'blocked', word: 'Blocked' }, left: '', reasons: [MISSING] },
			...{ opens: true, lacks: ['faces'], going: true, cancels: true }
		});
		const part = blocked.parts.find((one) => one.id === 'smart-search')!;
		expect(part).toMatchObject({
			...{ chip: { word: 'Up to date' }, going: false, cancels: false, lacks: [] }
		});
	});

	it('is Queued while a task of it has its turn to come, and In progress while one runs', () => {
		const queued = stage(
			record({ state: 'due', waiting: 1, parked: 5, left, ends: noEnd('first_files') })
		);
		expect(queued).toMatchObject({ chip: { word: 'Queued' }, left: 'Calculating', opens: false });
		const working = record({ state: 'working', running: 1, parked: 5, left, total: 6 });
		expect(stage(working).chip?.word).toBe('In progress');
	});

	it('says nothing of a Run now it does not offer, whatever a part of it has left', () => {
		const some = record({ left: { on_request: 60 }, done: 30, total: 90 });
		expect(stage(some).reasons).toEqual([MISSING]);
	});

	it('names each kind of models it lacks, once', () => {
		const semantic = record({ state: 'cannot_run', problem: 'No.', lacks: 'semantic' });
		expect(stage(semantic).lacks).toEqual(['faces', 'semantic']);
	});

	it('names no models where something else is in the way, or nothing is', () => {
		const broken = record({ state: 'cannot_run', problem: "The graphics card isn't there." });
		expect(row('identify', withPass('identify', broken)).lacks).toEqual([]);
		expect(row('scan').lacks).toEqual([]);
	});
});

describe('a part counted inside its task', () => {
	const chips = (standing: TaskRecord) =>
		row('generate', withPass('generate', standing)).parts.map((one) => one.chip);

	it('says In progress with its task while it has files left', () => {
		expect(row('generate').parts.map((one) => one.chip?.word)).toEqual([
			...['In progress', 'In progress']
		]);
	});

	it('says how many files it has left while its task rests', () => {
		const resting = record({ left: { on_request: 10 }, done: 40, total: 50 });
		expect(chips(resting)).toEqual([
			{ state: 'queued', word: '5 files left' },
			{ state: 'queued', word: '5 files left' }
		]);
	});

	it('says Up to date once every file of it is made, as its task does', () => {
		const made = queuePage({
			families: {
				...FAMILIES,
				generate: {
					...FAMILIES.generate,
					record: record({ refused: { thumbnails: 12 }, done: 50, total: 50 }),
					parts: FAMILIES.generate.parts.map((one) => ({ ...one, done: one.total }))
				}
			}
		});
		expect(row('generate', made).parts.map((one) => one.chip)).toEqual([
			{ state: 'done', word: 'Up to date' },
			{ state: 'done', word: 'Up to date' }
		]);
	});
});

describe('the figures of a row', () => {
	it('are its own record: how much is done, and the bar of it', () => {
		expect(row('scan').count).toEqual({ said: '40 of 50 files', share: 80 });
		expect(row('download').count).toEqual({ said: '3 runs queued' });
		expect(row('backup').count).toBeNull();
		expect(row('generate').parts[1].count).toEqual({ said: '5 of 10 files', share: 50 });
	});

	it('say what is read while a folder is still counted, with no whole to be a share of', () => {
		const counting = record({ state: 'working', done: 40, total: 60, ends: noEnd('counting') });
		const read = scan({ ...counting, left: { queued: 20, coming: 0, on_request: 0 } });
		expect(read.count).toEqual({ said: '40 files read', share: null });
		expect(read.left).toBe('Calculating');
		expect(read.reasons).toEqual([
			'40 files processed, 20 remaining.',
			'Calculating: counting the files in your library.'
		]);
	});

	it('hold a time or that one is worked out, and leave every other answer to the opened row', () => {
		const working = (ends: TaskRecord['ends']) => scan(record({ state: 'working', ends }));
		expect(working(range(7200, 18_000)).left).toMatch(/^About 2 to 5 hours$/);
		expect(working(noEnd('measuring')).left).toBe('Calculating');
		expect(working(noEnd('first_files')).left).toBe('Calculating');
		expect(working(noEnd('stalled'))).toMatchObject({
			...{ left: '', reasons: ['Waiting for other tasks.'] }
		});
		expect(chore(later('schedule', { at: NOW + 7200 })).left).toBe('In 2 hours');
		const settling = later('settling', { at: NOW + 60, said: 'x' });
		expect(chore(settling)).toMatchObject({
			...{ left: '', reasons: ['Waiting for changes to the library to finish.'] }
		});
	});

	it('counts the files left of what is no task, and offers no press for it', () => {
		const going = record({ state: 'working', done: 1000, total: 4000 });
		const page = queuePage({
			housekeeping: [choreOf('update_users', 'Update what Users see', going)]
		});
		expect(row('update_users', page)).toMatchObject({
			...{ count: { said: '1,000 of 4,000 files', share: 25 }, chip: { state: 'running' } },
			...{ going: false, cancels: false, which: [], run: null, runs: false }
		});
	});

	it('take the newest last run of the passes a stage is', () => {
		const last = (ended_at: number) => ({
			...{ ended_at, seconds: 60, outcome: 'done' as const, said: null }
		});
		const page = queuePage({
			families: {
				...FAMILIES,
				identify: passOf('Identify', record({ last: last(100) })),
				semantic: passOf('Describe files for Smart Search', record({ last: last(200) }))
			}
		});
		expect(row('identify', page).last?.ended_at).toBe(200);
	});

	it('say what starts a stage once, and each time a run takes by the parts it is of', () => {
		const idle = (n: number, slow: number) =>
			record({ total: n, left: { on_request: n }, would_take: range(slow / 2, slow) });
		const families = {
			...FAMILIES,
			identify: passOf('Identify', idle(40, 1200), {
				parts: [
					{
						...{ type: 'face_scan', product: 'faces', caption: 'files looked at for faces' },
						...{ done: 0, total: 40, on: true, paused: false }
					}
				]
			}),
			semantic: passOf('Describe files for Smart Search', idle(50, 2400))
		};
		expect(row('identify', queuePage({ families })).reasons).toEqual([
			'Identify faces takes about 10 to 20 minutes.',
			'They start when you click Run now.',
			'Describe files for Smart Search takes about 20 to 40 minutes.'
		]);
		const one = { ...families, semantic: passOf('x', record({ done: 5, total: 5 })) };
		expect(row('identify', queuePage({ families: one })).reasons).toEqual([
			'They start when you click Run now. A run takes about 10 to 20 minutes.'
		]);
	});

	it('name the folders a task waits for, apart from its sentences', () => {
		const folders = [{ id: 'f', name: 'Films' }];
		expect(scan(later('put_off', { folders, said: 'x' }))).toMatchObject({
			...{ waitingFor: folders, reasons: [] }
		});
		expect(scan(later('put_off', { said: 'Tried again soon.' })).reasons).toEqual([
			...['Tried again soon.']
		]);
	});

	it('say what a pause waits for, a scan the file it is on', () => {
		const pausing = { ...held('paused'), running: 1 };
		expect(scan(pausing).reasons).toEqual(['The scan pauses after the current file.']);
		expect(chore(pausing).reasons).toEqual(['Finishing the current file before pausing.']);
		expect(scan(held('paused')).reasons).toEqual([]);
	});
});

describe('what the presses reach', () => {
	it('pauses and cancels a row that is going, and neither one at rest', () => {
		expect(row('scan')).toMatchObject({ going: true, paused: false, cancels: true });
		expect(row('backup')).toMatchObject({ going: false, cancels: false });
		const paused = scan({ ...held('paused'), left: { queued: 4, coming: 0, on_request: 0 } });
		expect(paused).toMatchObject({ paused: true, cancels: true });
		expect(scan(held('paused'))).toMatchObject({ paused: true, cancels: false });
	});

	it('counts under Run all every task that would start, and asks of the blocked why not', () => {
		const { rows, tasks } = toRun(tableOf(queuePage(), TASKS, NOW));
		expect(rows.map((one) => one.id)).toEqual(['duplicates', 'backup', 'music']);
		expect(tasks).toEqual(['duplicates', 'backup', 'music', 'identify']);
	});

	it('reaches a run waiting for its hour or for changes, and none queued, paused or up to date', () => {
		const ready = (standing: TaskRecord) => chore(standing).ready;
		expect([later('settling'), later('schedule'), held('quiet_hours')].map(ready)).toEqual([
			...[true, true, true]
		]);
		expect([held('paused'), held('benchmark'), record({ state: 'due' })].map(ready)).toEqual([
			...[false, false, false]
		]);
		const upToDate = withPass('generate', record({ done: 5, total: 5 }));
		expect(row('generate', upToDate).ready).toBe(false);
		// A scan always has folders to look at.
		expect(scan(record({ done: 5, total: 5 })).ready).toBe(true);
	});

	it('counts no row it has no press for', () => {
		const idle = record({ left: { on_request: 5 }, total: 5 });
		const page = queuePage({
			families: {
				generate: passOf('Generate', record({ done: 5, total: 5 })),
				fingerprint: passOf('Fingerprint', idle)
			}
		});
		expect(toRun(tableOf(page, [TASKS[1]], NOW))).toEqual({ rows: [], tasks: [] });
	});

	it('asks a task of two rows once', () => {
		const idle = record({ left: { on_request: 5 }, total: 5 });
		const page = queuePage({
			families: {
				generate: passOf('Generate', idle),
				fingerprint: passOf('Fingerprint', idle, {
					runs: [{ task: 'generate', parts: ['fingerprints'] }]
				})
			}
		});
		const { rows, tasks } = toRun(tableOf(page, [TASKS[1]], NOW));
		expect(rows).toHaveLength(2);
		expect(tasks).toEqual(['generate']);
	});
});
