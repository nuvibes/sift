// SPDX-License-Identifier: AGPL-3.0-or-later

import type { components } from '$lib/api/schema';
import { ESTIMATING, ESTIMATING_FIRST_FILES, COUNTING_THE_LIBRARY } from './estimating';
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

export interface Count {
	said: string;
	share?: number | null;
}

export interface TaskRow {
	id: string;
	anchor?: string;
	title: string;
	help: string;
	chip: Chip | null;
	count: Count | null;
	left: string;
	last: LastRun | null;
	runs: boolean;
	when: string;
	reasons: string[];
	lacks: Schemas['ModelsOf'][];
	waitingFor: Schemas['NamedFolder'][];
	refused: Record<string, number>;
	unmade: boolean;
	failedRuns: number;
	going: boolean;
	paused: boolean;
	cancels: boolean;
	ready: boolean;
	which: Which[];
	run: Schemas['RunPress'] | null;
	task: TaskView | null;
	opens: boolean;
	parts: TaskRow[];
}

export interface TaskGroup {
	id: 'import' | 'other';
	rows: TaskRow[];
}

const STAGES: readonly string[] = ['scan', 'generate', 'identify'];
const OTHERS: readonly string[] = [
	'duplicates',
	'suggestions',
	'enrichment',
	'backup',
	'music',
	'music-lookup'
];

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

export function whatIsOff(row: TaskRow): TaskRow[] {
	if (isOff(row)) return [row];
	return row.parts.length > 0 && row.parts.every(isOff) ? row.parts : [];
}

export function toRun(groups: readonly TaskGroup[]): { rows: TaskRow[]; tasks: string[] } {
	const every = groups.flatMap((one) => one.rows);
	const rows = every.filter((one) => one.ready && one.run);
	const blocked = every.filter((one) => one.chip?.state === 'blocked' && !one.going);
	const asked = [...rows, ...blocked].flatMap((one) => (one.run ? [one.run.task] : []));
	return { rows, tasks: [...new Set(asked)] };
}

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

const OFF: Partial<Facts> & { run: null } = {
	chip: { state: 'queued', word: TURNED_OFF },
	left: '',
	reasons: [],
	lacks: [],
	...{ going: false, paused: false, cancels: false, ready: false, opens: false, unmade: false },
	run: null
};

const isOff = (row: TaskRow): boolean => Boolean(row.task?.off);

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
	const shown: Chip = rests && failedRuns > 0 ? { state: 'failed', word: COPY.failed } : chip;
	const unmade = rests && Object.keys(refused).length > 0;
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
	ESTIMATING,
	ESTIMATING_FIRST_FILES,
	COUNTING_THE_LIBRARY
]);

function leftSaid(lines: readonly RowOfTask[], now: number): string {
	const ends = lines.map(({ record }) => record.ends).filter((one) => one !== null);
	const said = ends
		.sort((a, b) => (farEnd(b) ?? Infinity) - (farEnd(a) ?? Infinity))
		.map((one) => endSaid(one) ?? '');
	if (said.some((one) => WAITS.has(one))) return ESTIMATING;
	const time = said.find((one) => /^[a-z]/.test(one));
	if (time) return capital(time);
	const later = lines.find(({ record }) => record.later)?.record.later;
	return later && (later.why === 'schedule' || later.why === 'quiet_hours')
		? capital(sayWhen(later.at, now))
		: '';
}

export const capital = (said: string) => said.charAt(0).toUpperCase() + said.slice(1);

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
	const waits = later && later.folders.length === 0 && ['settling', 'put_off'].includes(later.why);
	const end = endSaid(record.ends) ?? '';
	return [
		record.problem,
		paused && record.running > 0 ? pausing : null,
		held,
		waits ? laterSaid(later, now) : null,
		record.failed?.why ?? null,
		...(pass && !stuck ? startsAndTakes(record, when, of, most) : []),
		key === 'scan' && end === COUNTING_THE_LIBRARY && record.done > 0 ? doneOf(key, record) : null,
		/^[A-Z]/.test(end) && end !== ESTIMATING ? end : null
	]
		.filter((one): one is string => Boolean(one))
		.map(sentence);
}
