import type { components } from '$lib/api/schema';
import { SLOWER_IN_ECO } from '$lib/shell/when';
import { CALCULATING, CALCULATING_FIRST_FILES, COUNTING_THE_LIBRARY } from './calculating';
import {
	endSaid,
	lastSaid,
	stateOf,
	TURNED_OFF,
	UP_TO_DATE,
	wholeEnd,
	type TaskRecord,
	type Tone
} from './standing';
import { leftOf } from './left';
import { partsApart } from './rows-of-task';
import type { HistoryPiece } from '$lib/components/common/history';
import { pieceOf, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import type { Column } from '$lib/components/common/DataRows.svelte';
import { type BadgeState } from '$lib/components/common/Badge.svelte';
import { COPY } from './JobsScreen.search';
import { counted as grouped, filesSaid } from '$lib/entity/entity-counts';

/* ONE ROW PER FAMILY, and what the row says about the work folded under it. */

export type Job = components['schemas']['JobView'];
export type JobsPage = components['schemas']['JobsPage'];
export type Steps = components['schemas']['StepSummary'];
export type StepsPage = components['schemas']['StepsOfJob'];
export type RunPress = components['schemas']['RunPress'];

/** THE NOW TAB'S COLUMNS, declared once and read by both of its lists: the passes and
 * housekeeping above, and the queue below. */
export const ACTIVITY_COLUMNS: readonly Column[] = [
	{ id: 'name', label: COPY.columns.task, width: 'minmax(min(9rem, 14%), 1.35fr)' },
	// Progress is the bar and its count, one heading over both.
	{ id: 'bar', label: COPY.columns.progress, width: 'minmax(0, 0.65fr)' },
	{ id: 'count', width: 'minmax(0, 1.15fr)' },
	// The longest range is 298px, whole at this share of a wide list; in a narrow one it takes two lines.
	{ id: 'left', label: COPY.columns.left, width: 'minmax(min(11rem, 16%), 2.6fr)' },
	// The longest state is 324px with its mark, and a narrow list keeps a share for the task's name.
	{ id: 'status', label: COPY.columns.status, width: 'minmax(min(20.5rem, 24%), 2.85fr)' }
];

/** The queue's, on the same tracks: a row's name runs on under the bar's, whose place a row that
 * is not moving leaves empty, and Progress is headed over what it still holds. */
export const QUEUE_COLUMNS = ACTIVITY_COLUMNS.map(({ label, ...track }) => ({
	...track,
	label: track.id === 'bar' ? undefined : track.id === 'count' ? COPY.columns.progress : label
}));

/** How wide a row's actions are at the most, "Run now", two glyph buttons and the arrow: their
 * track, so they never stand over the status. */
export const ACTIVITY_ACTIONS = '13rem';

/** THE SAME LISTS ON A PHONE, as cards: one column, and each row draws its cells inside it, one
 * under another, in the order the columns read across (the name; its state, when and how many;
 * the bar). */
export const ACTIVITY_CARD: readonly Column[] = [{ id: 'card', width: 'minmax(0, 1fr)' }];

/** The actions track on a phone's cards: a job's two glyph presses and its arrow. */
export const ACTIVITY_CARD_ACTIONS = 'calc(3 * var(--control-height) + 2 * var(--space-1))';

/** A pile an Options action names: the rows it acts on, and where the list shows fewer (its steps
 * are folded under their tasks), the tasks the list shows first: "77 failed, 101 with their
 * steps". */
export function pile(rows: number, listed: number | undefined, word = ''): string {
	const said = `${rows.toLocaleString()}${word ? ` ${word}` : ''}`;
	if (listed === undefined || listed === rows) return said;
	return `${listed.toLocaleString()}${word ? ` ${word}` : ''}, ${rows.toLocaleString()} with their steps`;
}

/** The order a family's steps are counted out in: what is finished first, as it is read. */
const STEP_ORDER = ['done', 'failed', 'running', 'paused', 'blocked', 'queued', 'canceled'];

/** A count that may have stopped at the server's cap: "1,000+" then. */
function counted(value: number, steps: Steps): string {
	const said = value.toLocaleString();
	return steps.at_least && value >= steps.cap ? `${said}+` : said;
}

/** The folded row's line: "8 steps: 7 done, 1 running". */
export function stepsLine(steps: Steps | null | undefined): string | null {
	if (!steps || steps.count === 0) return null;
	const noun = steps.count === 1 && !steps.at_least ? 'step' : 'steps';
	const parts = STEP_ORDER.filter((state) => (steps.by_state[state] ?? 0) > 0).map(
		(state) => `${counted(steps.by_state[state], steps)} ${state}`
	);
	// A state the server counts and this list does not name is still said, after the rest.
	for (const [state, many] of Object.entries(steps.by_state)) {
		if (!STEP_ORDER.includes(state) && many > 0) parts.push(`${counted(many, steps)} ${state}`);
	}
	const head = `${counted(steps.count, steps)} ${noun}`;
	return parts.length > 0 ? `${head}: ${parts.join(', ')}` : head;
}

/** The ONE state a row shows. */
export function shownState(job: Job): Job['state'] {
	return job.steps?.state ?? job.state;
}

const TO_FINISH = ['queued', 'running', 'blocked', 'paused'];

function toFinish(by: Record<string, number>): number {
	return TO_FINISH.reduce((sum, state) => sum + (by[state] ?? 0), 0);
}

/** How many of a family's steps are still to finish: what a cancel on its top calls off. */
export function stepsLeft(steps: Steps | null | undefined): number {
	return steps ? toFinish(steps.by_state) : 0;
}

/** The fold the queue waits behind, over every run in it. */
export function foldSaid(page: JobsPage | null): string {
	const tallies = page?.tallies ?? {};
	const all = tallies.all ?? 0;
	return COPY.list.fold(all, all - toFinish(tallies));
}

/** Under the tabs, which count tasks (`tallies`), the rows they fold (`counts`), over the whole
 * queue: "3 tasks still to finish, 219,848 with their steps". */
function stepsToFinish(page: JobsPage | null, folded: boolean): string | null {
	if (!page || !folded) return null;
	const [tasks, rows] = [toFinish(page.tallies ?? {}), toFinish(page.counts)];
	if (rows <= tasks) return null;
	return pile(rows, tasks, tasks === 1 ? 'run still to finish' : 'runs still to finish');
}

/** Said over the Task Queue whether it is open or shut: the steps still to finish, and what
 * failed (one run by its task and what it was on, more counted), so a failure is never folded
 * away. Empty when there is neither. */
export function queueGlance(page: JobsPage | null, folded: boolean): HistoryPiece[] {
	const steps = stepsToFinish(page, folded);
	const failed = page?.tallies?.failed ?? 0;
	const said: ToastPiece[] = steps ? [{ text: `${steps}.${failed > 0 ? ' ' : ''}` }] : [];
	if (failed > 0) said.push(...failedRuns(failed, page?.failed_task));
	return said.map(pieceOf);
}

function failedRuns(failed: number, task: JobsPage['failed_task'] | undefined): ToastPiece[] {
	if (failed !== 1 || !task) return [{ text: COPY.list.failed(failed) }];
	const on = task.subject ? [{ text: COPY.list.failedOn }, subjectPiece(task, task.subject)] : [];
	return [{ text: COPY.list.failedOne(task.name) }, ...on, { text: COPY.list.failedEnd }];
}

/** What a named task was about, as the way to it. */
export function subjectPiece(
	task: components['schemas']['NamedTask'],
	subject: string
): ToastPiece {
	return task.subject_kind && task.subject_id
		? thing(task.subject_kind, task.subject_id, subject)
		: { text: subject };
}

/* ---------------------------------------------------------------------------------------------
 * THE LONG PASSES, as the Activity screen reads them. */

/** The order the passes are read in. Declared here, not taken from the object's keys: what comes
 *  back is a map, and the order of its keys is not something to hang a stable screen on. */
const FAMILY_ORDER = ['scan', 'generate', 'fingerprint', 'identify', 'semantic'];

/** One kind of work inside a pass, counted on its own: a sub-row under the pass. */
export interface PassPart {
	/** The kind's job type on the wire, which keys the row and names it to a pause or a cancel. */
	type: string;
	/** Switched off with nothing of it queued: drawn, and counted in none of the pass's figures. */
	off: boolean;
	paused: boolean;
	/** What one file of the work is, in the words its handler declared. */
	label: string;
	progress: number;
	count: string;
}

/** One of the long passes, ready to draw. */
export interface Pass {
	/** The family's key on the wire, which is what a press acts on. */
	id: string;
	title: string;
	/** Its state's word, that word's colour, and what the state means. */
	now: string;
	tone: Tone;
	hint: string;
	/** When all of its work ends, or nothing where nothing counts down. */
	when: string;
	/** Why it can't run, or what starts the files nothing is queued for: a line of the row's own. */
	aside: string | null;
	/** What sets the pace, or the long Calculating sentence, on that line too. */
	pace: string | null;
	/** Whether `when` points at the setting that decides it. */
	settingLink: boolean;
	progress: number;
	done: string;
	/** Each kind of its work with a count of its own, when there is MORE THAN ONE. */
	parts: PassPart[];
	/** The task this pass IS on Tasks, or null. */
	task: string | null;
	runs: RunPress[];
	paused: boolean;
	/** Under way or next: its own row then draws its bar, sub-rows or not. */
	moving: boolean;
	/** Why its last run failed, while that failure stands and nothing runs. */
	why: string | null;
	/** Files its products can't be made for, and those products. */
	leftOut: number;
	leftOutOf: string[];
	/** The library folders that do not answer, where all of its work waits for them. */
	waitingFor: components['schemas']['NamedFolder'][];
	record: TaskRecord;
}

/** What the page does not carry: each task's When by task id. */
export interface Around {
	whens?: Readonly<Record<string, string>>;
}

/* A time-left window stands alone in its column: so it opens with a capital, as a cell does. */
function standsAlone(window: string): string {
	return window.charAt(0).toUpperCase() + window.slice(1);
}

/** What a sub-task switched off says beside its count: why its files are not in the pass's. */
const SUB_TASK_OFF = TURNED_OFF;

/** Where a switched-off pass is switched back on. */
const CHANGE_IN_IMPORTING = 'Turn on in Import tasks';

type Declared = NonNullable<JobsPage['families']>[string];

/** The passes the server declared, each as its record says it. `now` is the moment read against. */
export function passes(page: JobsPage | null, around: Around = {}, now = 0): Pass[] {
	const eco = inEcoMode(page);
	return FAMILY_ORDER.flatMap((family) => {
		const declared = page?.families?.[family];
		if (!declared) return [];
		const { record } = declared;
		const { word, tone, hint } = stateOf(record, now, true);
		const time = endSaid(wholeEnd(record), eco) ?? '';
		// The cell says only Calculating, whatever is being calculated: a reason in it would stand
		// five lines tall in the narrow column. The reason takes the row's own line.
		const long = time === CALCULATING_FIRST_FILES || time === COUNTING_THE_LIBRARY;
		const off = record.state === 'off';
		const moving = record.state === 'working' || record.state === 'due';
		return [
			{
				id: family,
				title: declared.label,
				now: word,
				tone,
				hint,
				when: off ? CHANGE_IN_IMPORTING : long ? CALCULATING : standsAlone(time),
				aside: record.problem ?? startsSaid(record, whenOf(family, declared, around), eco),
				pace: off ? null : (declared.pace ?? (long ? time : null)),
				settingLink: off,
				progress: record.total > 0 ? (record.done / record.total) * 100 : 0,
				done: doneOf(family, record),
				parts: partsOf(declared),
				task: declared.task || null,
				runs: declared.runs ?? [],
				paused: record.held?.by === 'paused',
				moving,
				why: record.failed?.why ?? null,
				leftOut: Object.values(record.refused).reduce((sum, files) => sum + files, 0),
				leftOutOf: Object.keys(record.refused),
				waitingFor: record.later?.folders ?? [],
				record
			}
		];
	});
}

/** What starts the files nothing is queued for: apart from the state, which is short enough to
 * read whole in its chip, and never said of files that have a task. */
function startsSaid(record: TaskRecord, when: string | undefined, eco: boolean): string | null {
	const { coming, on_request: pressed } = record.left;
	if (record.state === 'off' || record.state === 'cannot_run') return null;
	if (record.state === 'idle') {
		const starts = COPY.starts(pressed, coming + record.left.queued, when);
		return [starts, takesSaid(record, eco)].filter(Boolean).join(' ') || null;
	}
	return pressed > 0 ? COPY.startsMore(pressed) : null;
}

/** What a run over the files a task at rest has left would take, or null where that isn't known. */
export function takesSaid(record: TaskRecord, eco: boolean): string | null {
	const about = endSaid(record.would_take, eco);
	return about ? COPY.takes(about) : null;
}

/** The When of the task a pass runs as: of several tasks, the one they share, or none where they
 * differ. */
function whenOf(family: string, declared: Declared, around: Around): string | undefined {
	const runs = declared.runs ?? [];
	const tasks =
		declared.task || runs.length === 0 ? [declared.task || family] : runs.map((run) => run.task);
	const whens = new Set(tasks.map((one) => around.whens?.[one]));
	return whens.size === 1 ? [...whens][0] : undefined;
}

/** How long one pass has left, as its row's Time left says it: a range, or why there is none; null
 * before the page is read and while nothing counts down. */
export function passTime(page: JobsPage | null, family: string): string | null {
	const record = page?.families?.[family]?.record;
	return record ? endSaid(wholeEnd(record), inEcoMode(page)) || null : null;
}

/** Whether Sift keeps to a share of the device now (eco mode), so every time it says is slower on
 * purpose: stepping back, and turbo mode not pressed. */
export function inEcoMode(page: Pick<JobsPage, 'stepping_back' | 'turbo_mode'> | null): boolean {
	return page?.stepping_back === true && page.turbo_mode !== true;
}

/** An end as a status line says it, before its full stop: "About 12 hours left", "About
 * 12 hours left, slower in eco mode", or the pass's own sentence ("Waiting for Generate"). */
export function sayLeft(said: string): string {
	if (/^[A-Z]/.test(said)) return said.replace(/\.$/, '');
	const eco = `, ${SLOWER_IN_ECO}`;
	const time = said.endsWith(eco) ? said.slice(0, -eco.length) : said;
	return `${time.charAt(0).toUpperCase()}${time.slice(1)} left${time === said ? '' : eco}`;
}

/** The line under the bar: done of what wants doing. While a folder is still being counted there is
 * no whole to be done of, so what is read and what is left are said apart: a total that is not
 * known yet falls and rises as folders are listed. */
export function doneOf(family: string, record: TaskRecord): string {
	const counting = wholeEnd(record)?.unknown === 'counting';
	if (family === 'scan' && counting && record.done > 0)
		return COPY.reading(record.done, leftOf(record));
	if (record.total > 0) return `${grouped(record.done)} of ${filesSaid(record.total)}`;
	return record.state === 'idle' ? UP_TO_DATE : '';
}

/** The parts a row draws on their own lines: two or more, or none. See `Pass.parts`. */
function partsOf(declared: NonNullable<JobsPage['families']>[string]): PassPart[] {
	return partsApart(declared.parts ?? []).map((part) => {
		const finished = Math.min(part.done, part.total);
		const off = part.on === false;
		const count = `${grouped(finished)} of ${filesSaid(part.total)}`;
		return {
			type: part.type,
			off,
			paused: part.paused ?? false,
			label: part.caption.charAt(0).toUpperCase() + part.caption.slice(1),
			progress: (finished / part.total) * 100,
			count: off ? `${count} \u00b7 ${SUB_TASK_OFF}` : count
		};
	});
}

/** The chip the "Now" column draws for a tone: up to date is Done's, waiting on something is
 * Blocked's, work under way is the In progress chip the job rows under it wear, and anything
 * else is quiet. */
export function nowState(tone: Tone): BadgeState {
	if (tone === 'good') return 'done';
	if (tone === 'warn') return 'blocked';
	if (tone === 'accent') return 'running';
	return 'queued';
}

/* ---------------------------------------------------------------------------------------------
 * THE HOUSEKEEPING, drawn beside the passes with the same four columns. */

export type ChoreView = {
	id: string;
	title: string;
	now: string;
	tone: Tone;
	hint: string;
	when: string;
	last: string;
	/** Why the last run failed, or null for one that did not. */
	why: string | null;
	task: string | null;
	record: TaskRecord;
};

export function chores(page: JobsPage | null, now: number): ChoreView[] {
	return (page?.housekeeping ?? []).map(({ job_type, label, task, record }) => {
		const { word, tone, hint } = stateOf(record, now, false);
		return {
			id: job_type,
			title: label,
			now: word,
			tone,
			hint,
			when: standsAlone(endSaid(record.ends) ?? ''),
			last: lastSaid(record, now),
			why: record.last?.outcome === 'failed' ? (record.last.said ?? null) : null,
			task: task || null,
			record
		};
	});
}
