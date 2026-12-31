// SPDX-License-Identifier: AGPL-3.0-or-later
/* The table on Tasks and Activity: every task once, its schedule, progress and last run in one row,
 * read from the records the server sends (`standing`). Nothing here counts or judges. */

import type { components } from '$lib/api/schema';
import { CALCULATING, CALCULATING_FIRST_FILES, COUNTING_THE_LIBRARY } from './calculating';
import { doneOf, partsTake, startsSaid, type JobsPage } from './family';
import { COPY } from './JobsScreen.search';
import type { Which } from './queue.svelte';
import { partsApart, refusedOf, standingOf, type RowOfTask } from './rows-of-task';
import {
	chipOfTask,
	endSaid,
	farEnd,
	heldSaid,
	laterSaid,
	TURNED_OFF,
	UP_TO_DATE,
	type Chip,
	type TaskRecord
} from './standing';
import { sayWhen } from '$lib/shell/when';
import { counted, filesSaid } from '$lib/entity/entity-counts';

type Schemas = components['schemas'];
type TaskView = Schemas['TaskView'];
type LastRun = Schemas['LastRun'];

/** How much of a row's work is done, in words, and as a share where the whole is known. */
export interface Count {
	said: string;
	/** Of a hundred; null while the whole is not known, undefined where there is no bar to draw. */
	share?: number | null;
}

/** One row of the table: a task, or a part of one under it. */
export interface TaskRow {
	id: string;
	/** The address a search or a link lands on. */
	anchor?: string;
	title: string;
	/** What the task does, in one sentence. */
	help: string;
	/** The state in a word or two; null only before the queue is read. */
	chip: Chip | null;
	count: Count | null;
	/** When it ends or starts, as a cell says it; empty where nothing can. */
	left: string;
	last: LastRun | null;
	/** Whether a last run is anything to say of it: not of a part counted inside its task. */
	runs: boolean;
	/** Its When, as the server words it; empty for work no When starts. */
	when: string;
	/** Why it stands as it does, each a sentence, in the opened row. */
	reasons: string[];
	/** Whose models aren't here, by their settings section: the opened row leads to the download. */
	lacks: Schemas['ModelsOf'][];
	/** The library folders it waits for, where all of its work does. */
	waitingFor: Schemas['NamedFolder'][];
	/** Files its products could not be made for, by product. */
	refused: Record<string, number>;
	/** At rest with files it could not make something for: done, and somebody may want to look. */
	unmade: boolean;
	/** Runs of it that failed and that nothing has answered yet. */
	failedRuns: number;
	/** Work of it is queued or under way, so there is something to pause. */
	going: boolean;
	paused: boolean;
	/** Whether a cancel would call anything off. */
	cancels: boolean;
	/** Whether Run all starts it: it has something to do and none of it is queued or paused. */
	ready: boolean;
	/** What a pause, a resume or a cancel of it names. */
	which: Which[];
	/** What its Run now presses, or null where nothing is run by hand. */
	run: Schemas['RunPress'] | null;
	/** The task it is, for its When, its parts and its dry run; null for work that is no task. */
	task: TaskView | null;
	/** It opens by itself: somebody has to act on what it says. */
	opens: boolean;
	parts: TaskRow[];
}

export interface TaskGroup {
	id: 'import' | 'other';
	rows: TaskRow[];
}

/** The stages a file goes through, in order, and the page's own rows no task stands for. */
const STAGES: readonly string[] = ['scan', 'generate', 'identify'];
/** What is read under the stages, in this order; a task not named here comes after them. */
const OTHERS: readonly string[] = [
	'duplicates',
	'suggestions',
	'enrichment',
	'backup',
	'music',
	'music-lookup'
];

/* The state one row shows for work that is several records: the first of these any of it is in. */
const FIRST: readonly TaskRecord['state'][] = [
	'working',
	'held',
	'due',
	'later',
	'cannot_run',
	'idle',
	'off'
];

const GOING: ReadonlySet<TaskRecord['state']> = new Set(['working', 'due', 'later', 'held']);

/** Every task, in its group, as the page and the list of tasks say it now. */
export function tableOf(
	page: JobsPage | null,
	tasks: readonly TaskView[],
	now: number
): TaskGroup[] {
	const byId = new Map(tasks.map((one) => [one.id, one]));
	const read = new Set(tasks.flatMap((one) => one.reads));
	const stages = STAGES.flatMap((id) => byId.get(id) ?? []);
	const place = (id: string) => (OTHERS.includes(id) ? OTHERS.indexOf(id) : OTHERS.length);
	const others = tasks
		.filter((one) => !STAGES.includes(one.id) && !read.has(one.id))
		.sort((a, b) => place(a.id) - place(b.id));
	const chores = (page?.housekeeping ?? []).filter((one) => !one.task);
	return [
		{ id: 'import', rows: stages.flatMap((one) => stageRows(one, byId, page, now)) },
		{
			id: 'other',
			rows: [
				...others.map((one) => taskRow(one, standingOf(one, page), page, now)),
				...chores.map((one) => choreRow(one, now))
			]
		}
	];
}

/** The rows a feature's switch turns off: the row itself, or every part of it where each is. */
export function whatIsOff(row: TaskRow): TaskRow[] {
	if (isOff(row)) return [row];
	return row.parts.length > 0 && row.parts.every(isOff) ? row.parts : [];
}

/** How many tasks Run all starts, and the ids it sends: two rows can be one task's work. */
export function toRun(groups: readonly TaskGroup[]): { rows: TaskRow[]; tasks: string[] } {
	const every = groups.flatMap((one) => one.rows);
	const rows = every.filter((one) => one.ready && one.run);
	/* What can't run is asked too, so the answer says why in the task's own words. */
	const blocked = every.filter((one) => one.chip?.state === 'blocked' && !one.going);
	const asked = [...rows, ...blocked].flatMap((one) => (one.run ? [one.run.task] : []));
	return { rows, tasks: [...new Set(asked)] };
}

/* A stage's rows. One that reads several tasks' Whens is those tasks, so it is one row with each
   under it; any other is a row for each pass its press makes. */
function stageRows(
	task: TaskView,
	byId: ReadonlyMap<string, TaskView>,
	page: JobsPage | null,
	now: number
): TaskRow[] {
	const lines = standingOf(task, page);
	if (task.reads.length > 0) {
		const parts = task.reads
			.flatMap((id) => byId.get(id) ?? [])
			.map((one) => taskRow(one, standingOf(one, page), page, now));
		const row = { ...taskRow(task, named(lines, parts), page, now), parts };
		return [parts.length > 0 && parts.every(isOff) ? { ...row, ...OFF } : row];
	}
	if (lines.length === 0) return [taskRow(task, lines, page, now)];
	return lines.map((line, at) => {
		const row = taskRow(task, [line], page, now);
		if (at === 0) return row;
		const run = page?.families?.[line.key]?.runs.find((one) => one.task === task.id) ?? null;
		const { fingerprint } = COPY.does;
		return { ...row, id: line.key, anchor: undefined, title: line.title, help: fingerprint, run };
	});
}

/* The rows of a task that is several, each by the parts that have files left in it, so a time says
   which it is of. One such row is the whole run, and needs no name. */
function named(lines: readonly RowOfTask[], parts: readonly TaskRow[]): readonly RowOfTask[] {
	if (lines.filter(({ record }) => record.would_take).length < 2) return lines;
	const of = (key: string) =>
		parts.filter((one) => one.ready && one.task?.rows.some((row) => row.key === key));
	return lines.map((line) => ({ ...line, of: of(line.key).map((one) => one.title) }));
}

function taskRow(
	task: TaskView,
	lines: readonly RowOfTask[],
	page: JobsPage | null,
	now: number
): TaskRow {
	const facts = factsOf(lines, task.when, now);
	const when = task.whens.find((one) => one.value === task.when)?.label;
	// Upkeep with no row on Activity: its last run is on the task alone.
	const last = facts.last ?? (task.record ? task.last : null);
	return {
		...facts,
		...(task.off ? OFF : {}),
		id: task.id,
		anchor: `tasks.${task.id}.when`,
		title: task.title,
		help: task.explain,
		last,
		runs: true,
		when: when ?? COPY.mixed,
		which: whichOf(task),
		run: task.off ? null : { task: task.id, parts: null },
		task,
		parts:
			lines.length === 1 ? partRows(lines[0], task, page, task.off ? OFF.chip : facts.chip) : []
	};
}

/* What a pause of a task names: the passes it is all of, its own types of the others, and the types
   of a task that is no pass. */
function whichOf(task: TaskView): Which[] {
	const passes = task.rows.flatMap(({ key, parts }): Which[] =>
		key in PASSES ? (parts.length > 0 ? types(parts) : [{ family: key as Which['family'] }]) : []
	);
	return passes.length > 0 ? passes : types(task.types);
}

const types = (named: readonly string[]): Which[] => named.map((type) => ({ type }));

const PASSES: Record<NonNullable<Which['family']>, true> = {
	scan: true,
	generate: true,
	fingerprint: true,
	identify: true,
	semantic: true,
	other: true
};

/* Work that is no task of the queue: its row counts files, and nothing pauses or cancels it. */
const NO_TASK: ReadonlySet<string> = new Set(['update_users']);

function choreRow(chore: Schemas['Chore'], now: number): TaskRow {
	const line = { key: chore.job_type, title: chore.label, pass: false, record: chore.record };
	const alone = NO_TASK.has(chore.job_type);
	return {
		...factsOf([line], undefined, now),
		...(alone ? { going: false, cancels: false, count: countOf({ ...line, pass: true }) } : {}),
		id: chore.job_type,
		title: chore.label,
		help: COPY.does[chore.job_type as keyof typeof COPY.does] ?? '',
		runs: !alone,
		when: '',
		ready: false,
		which: alone ? [] : [{ type: chore.job_type }],
		run: null,
		task: null,
		parts: []
	};
}

/* The kinds of the task's own work in a pass, where they are more than one: each its own count, and
   its own pause. What another task makes there stands on that task's row. */
function partRows(
	{ key, record }: RowOfTask,
	task: TaskView,
	page: JobsPage | null,
	ofTask: Chip | null | undefined
): TaskRow[] {
	const pass = page?.families?.[key];
	if (!pass || record.total === 0) return [];
	const own = task.rows.find((one) => one.key === key)?.parts ?? [];
	const mine = pass.parts.filter((one) => own.length === 0 || own.includes(one.type));
	return partsApart(mine).map((part) => {
		const done = Math.min(part.done, part.total);
		const paused = part.paused === true;
		const left = part.total - done;
		const going = left > 0 && GOING.has(record.state);
		const refused = refusedOf(record, [part]);
		return {
			id: part.type,
			title: part.caption.charAt(0).toUpperCase() + part.caption.slice(1),
			help: '',
			chip: partChip(left, paused, going || task.off ? ofTask : null),
			count: { said: ofFiles(done, part.total), share: (done / part.total) * 100 },
			left: '',
			last: null,
			runs: false,
			when: '',
			reasons: [],
			lacks: [],
			waitingFor: [],
			refused,
			unmade: record.state === 'idle' && Object.keys(refused).length > 0,
			failedRuns: 0,
			going,
			paused,
			cancels: going,
			ready: false,
			which: [{ type: part.type }],
			run: null,
			task: null,
			opens: false,
			parts: []
		};
	});
}

/* A part says where it stands as a task does: paused, at work with its task (or off with it), done,
   or how many files it has left. */
function partChip(left: number, paused: boolean, withTask: Chip | null | undefined): Chip {
	if (paused) return { state: 'paused', word: COPY.isPaused };
	if (withTask) return withTask;
	return left === 0
		? { state: 'done', word: UP_TO_DATE }
		: { state: 'queued', word: COPY.left(left) };
}

const ofFiles = (done: number, total: number) => `${counted(done)} of ${filesSaid(total)}`;

type Facts = Omit<
	TaskRow,
	'id' | 'title' | 'help' | 'runs' | 'when' | 'which' | 'run' | 'task' | 'parts'
>;

const NOT_READ: Facts = {
	chip: null,
	count: null,
	left: '',
	last: null,
	reasons: [],
	lacks: [],
	waitingFor: [],
	refused: {},
	unmade: false,
	failedRuns: 0,
	going: false,
	paused: false,
	cancels: false,
	ready: false,
	opens: false
};

/* Turned off by its feature's own switch, whatever its work would need: the row says that, and the
   opened row where to turn it on. */
const OFF: Partial<Facts> & { run: null } = {
	chip: { state: 'queued', word: TURNED_OFF },
	left: '',
	reasons: [],
	lacks: [],
	...{ going: false, paused: false, cancels: false, ready: false, opens: false, unmade: false },
	run: null
};

/** Whether a feature's own switch turns a row off, and not only its When. */
const isOff = (row: TaskRow): boolean => Boolean(row.task?.off);

/** What one row says of the records it is: the state that comes first, the count of the one with
 * the most left, the end that is last. */
function factsOf(lines: readonly RowOfTask[], when: string | undefined, now: number): Facts {
	if (lines.length === 0) return NOT_READ;
	const [lead] = [...lines].sort(
		(a, b) => FIRST.indexOf(a.record.state) - FIRST.indexOf(b.record.state)
	);
	const behind = lines.reduce((most, one) => (leftIn(one) > leftIn(most) ? one : most));
	const { chip, starts } = chipOfTask(lead.record, now, lead.pass);
	const on = lines.filter(({ record }) => record.state !== 'off');
	const paused = on.length > 0 && on.every(({ record }) => record.held?.by === 'paused');
	const refused = Object.assign({}, ...lines.map(({ record }) => record.refused ?? {}));
	const failedRuns = lines.reduce((sum, { record }) => sum + (record.failed?.runs ?? 0), 0);
	const rests = lead.record.state === 'idle';
	/* Failed is a run's word: files it could not make something for leave the task done. */
	const shown: Chip = rests && failedRuns > 0 ? { state: 'failed', word: COPY.failed } : chip;
	const unmade = rests && Object.keys(refused).length > 0;
	// What waits for a download can be paused and canceled, as what waits for its turn can.
	const parked = lead.record.state === 'cannot_run' && on.some(({ record }) => record.parked > 0);
	const going = GOING.has(lead.record.state) || parked;
	const stuck = lead.record.state === 'cannot_run';
	return {
		chip: shown,
		count: countOf(behind),
		left: leftSaid(lines, now),
		last: newest(lines),
		reasons: [...new Set(lines.flatMap((one) => reasonsOf(one, when, now, one === behind, stuck)))],
		lacks: [...new Set(lines.flatMap(({ record }) => record.lacks ?? []))],
		waitingFor: lines.flatMap(({ record }) => record.later?.folders ?? []),
		refused,
		unmade,
		failedRuns,
		going,
		paused,
		cancels: going && on.some(({ record }) => outstanding(record)),
		ready: starts || (rests && on.some(hasWork)),
		opens: unmade || shown.state === 'blocked' || shown.state === 'failed'
	};
}

const leftIn = ({ record }: RowOfTask) => record.total - record.done;

function outstanding(record: TaskRecord): boolean {
	return (
		record.running + record.waiting + record.parked + record.left.queued > 0 ||
		record.state === 'later'
	);
}

/* A pass has files left; a scan and a run over the library always have something to look at. */
function hasWork({ pass, key, record }: RowOfTask): boolean {
	return !pass || key === 'scan' || record.total > record.done;
}

function newest(lines: readonly RowOfTask[]): LastRun | null {
	return lines.reduce<LastRun | null>((found, { record }) => {
		const { last } = record;
		return last && (!found || last.ended_at > found.ended_at) ? last : found;
	}, null);
}

function countOf({ pass, key, record }: RowOfTask): Count | null {
	if (!pass) {
		const waiting = record.left.queued;
		return waiting > 1 ? { said: COPY.runsQueued(waiting) } : null;
	}
	if (key === 'scan' && record.done > 0 && record.ends?.unknown === 'counting')
		return { said: COPY.reading(record.done, 0), share: null };
	if (record.total === 0) return null;
	return {
		said: ofFiles(record.done, record.total),
		share: (record.done / record.total) * 100
	};
}

const WAITS: ReadonlySet<string> = new Set([
	CALCULATING,
	CALCULATING_FIRST_FILES,
	COUNTING_THE_LIBRARY
]);

/* The cell holds a time or that one is being worked out; every other answer is a sentence, and the
   opened row's (`reasonsOf`). */
function leftSaid(lines: readonly RowOfTask[], now: number): string {
	const ends = lines.map(({ record }) => record.ends).filter((one) => one !== null);
	const said = ends
		.sort((a, b) => (farEnd(b) ?? Infinity) - (farEnd(a) ?? Infinity))
		.map((one) => endSaid(one) ?? '');
	if (said.some((one) => WAITS.has(one))) return CALCULATING;
	const time = said.find((one) => /^[a-z]/.test(one));
	if (time) return capital(time);
	const later = lines.find(({ record }) => record.later)?.record.later;
	return later && (later.why === 'schedule' || later.why === 'quiet_hours')
		? capital(sayWhen(later.at, now))
		: '';
}

/** Words standing alone in a cell open with a capital. */
export const capital = (said: string) => said.charAt(0).toUpperCase() + said.slice(1);

/* What starts the files a task has left, and what a run takes: of a task priced in several pieces,
   what starts them is said once, and each time by the parts it is of. */
function startsAndTakes(
	record: TaskRecord,
	when: string | undefined,
	of: readonly string[] | undefined,
	most: boolean
): (string | null)[] {
	if (!of || of.length === 0 || record.state !== 'idle') return [startsSaid(record, when, false)];
	const starts = most ? startsSaid({ ...record, would_take: null }, when, false) : null;
	return [starts, partsTake(record, of)];
}

const sentence = (said: string) => (/[.?!]$/.test(said) ? said : `${said}.`);

function reasonsOf(
	{ pass, key, record, of }: RowOfTask,
	when: string | undefined,
	now: number,
	most: boolean,
	stuck: boolean
): string[] {
	const paused = record.held?.by === 'paused';
	const pausing = key === 'scan' ? COPY.scanStops : COPY.finishing;
	const held = !record.held ? null : paused ? null : heldSaid(record.held);
	const { later } = record;
	// The folders themselves are said as the way to each (`waitingFor`).
	const waits = later && later.folders.length === 0 && ['settling', 'put_off'].includes(later.why);
	const end = endSaid(record.ends) ?? '';
	return [
		record.problem,
		paused && record.running > 0 ? pausing : null,
		held,
		waits ? laterSaid(later, now) : null,
		record.failed?.why ?? null,
		// A row that can't run offers no Run now to say it of.
		...(pass && !stuck ? startsAndTakes(record, when, of, most) : []),
		// The reading so far and what is still to read, while there is no whole to be done of.
		key === 'scan' && end === COUNTING_THE_LIBRARY && record.done > 0 ? doneOf(key, record) : null,
		// Why no time is said, where the cell says only that one is being worked out, or nothing.
		/^[A-Z]/.test(end) && end !== CALCULATING ? end : null
	]
		.filter((one): one is string => Boolean(one))
		.map(sentence);
}
