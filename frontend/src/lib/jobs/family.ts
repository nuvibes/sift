import type { components } from '$lib/api/schema';
import { NOT_ENOUGH_TO_SAY, SLOWER_IN_ECO, sayWindow } from '$lib/shell/when';
import { sayDuration } from './labels';
import {
	CALCULATING,
	CALCULATING_FIRST_FILES,
	COUNTING_THE_LIBRARY,
	MEASURING
} from './calculating';
import { sayAgo } from '$lib/shell/when';
import type { HistoryPiece } from '$lib/components/common/history';
import { pieceOf, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import type { Column } from '$lib/components/common/DataRows.svelte';
import { LABELS, type BadgeState } from '$lib/components/common/Badge.svelte';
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

/** How many of a family's steps are still to finish: what a cancel on its top calls off. */
export function stepsLeft(steps: Steps | null | undefined): number {
	if (!steps) return 0;
	return TO_FINISH.reduce((sum, state) => sum + (steps.by_state[state] ?? 0), 0);
}

/** Under the tabs, which count tasks (`tallies`), the rows they fold (`counts`), over the whole
 * queue: "3 tasks still to finish, 219,848 with their steps". */
function stepsToFinish(page: JobsPage | null, folded: boolean): string | null {
	if (!page || !folded) return null;
	const sum = (by: Record<string, number>) =>
		TO_FINISH.reduce((total, state) => total + (by[state] ?? 0), 0);
	const [tasks, rows] = [sum(page.tallies ?? {}), sum(page.counts)];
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

/** What a pass's time column says when the work cannot run at all and the server gave no reason. */
export const WAITING_FOR_RUNTIME = 'Waiting until recognition can run';

/** The tone of the word in the "Now" column, in the shared Badge/pill vocabulary. */
type PassTone = 'good' | 'warn' | 'accent' | 'plain';

/** One kind of work inside a pass, counted on its own: a sub-row under the pass. */
export interface PassPart {
	/** The kind's job type on the wire, which keys the row and names it to a pause or a cancel. */
	type: string;
	/** Switched off with nothing of it queued: drawn, and counted in none of the pass's figures. */
	off: boolean;
	/** Whether somebody paused this sub-task. */
	paused: boolean;
	/** The name cell: what one file of the work is, in the words its handler declared:
	 *  "Files looked at for faces". */
	label: string;
	/** Done over what wants doing, 0-100. The bar. */
	progress: number;
	/** The count cell: "9,000 of 100,000". */
	count: string;
}

/** One of the long passes, ready to draw. */
export interface Pass {
	/** The family's key on the wire, which is what a press acts on. */
	id: string;
	/** The family's name, as the server labels it. */
	title: string;
	/** The word in the "Now" column: what this pass is doing, or why it is doing nothing. */
	now: string;
	/** How to colour that word. */
	tone: PassTone;
	/** The "Time left" column: a range, Calculating and what it waits for, or nothing where the
	 *  Status column says why the pass is not running. */
	when: string;
	/** A sentence said with the time (what waits for its own run, or why the pass can't run), or null:
	 * under the cells in columns, after the time on a phone's card. */
	aside: string | null;
	/** What sets the pace, or the long Calculating sentence, on a line of the row's own under its
	 * cells, or null. */
	pace: string | null;
	/** Whether `when` is a pointer at the setting that decides it, rather than a plain sentence. */
	settingLink: boolean;
	/** How much of the pass's work is finished, 0-100. The bar, and nothing else. */
	progress: number;
	/** The line under the bar: what is done out of what wants doing. */
	done: string;
	/** Each kind of the pass's work with a count of its own, when there is MORE THAN ONE. */
	parts: PassPart[];
	/** The task this pass IS on Tasks, whose row is where it is run and scheduled, or null. */
	task: string | null;
	/** What Run now presses: each task, or the part of it that is this pass's. */
	runs: RunPress[];
	/** Whether somebody paused this pass: nothing new of it starts until Resume. */
	paused: boolean;
	/** Whether work of it is under way: its own row then draws its bar and count, sub-rows or not. */
	moving: boolean;
	/** Whether this pass is allowed to do anything: switched on, and able to run here. */
	allowed: boolean;
	/** Why its last run failed, while that failure stands and nothing runs, or null. */
	why: string | null;
	/** Files its products gave up on, and those products: the Now column's "1 left out". */
	leftOut: number;
	leftOutOf: string[];
	/** The library folders that do not answer, where the Now column says every task waits for one. */
	waitingFor: components['schemas']['NamedFolder'][];
}

/** What the page does not carry: each task's When by task id, and each product's left-out files. */
export interface Around {
	whens?: Readonly<Record<string, string>>;
	leftOut?: Readonly<Record<string, number>>;
}

/** The products whose left-out files are each pass's, by the keys the build sheet gives them. */
const LEFT_OUT_OF: Readonly<Record<string, readonly string[]>> = {
	generate: ['thumbnails', 'previews', 'sprites'],
	fingerprint: ['fingerprints', 'music'],
	identify: ['faces', 'watermarks'],
	semantic: ['meaning']
};

/** Which task on Tasks a pass or a chore is, as the server says it: a fact about the server's
 * registrations, carried on the wire, never a map here. */
function taskOf(declared: { task: string | null }): string | null {
	return declared.task || null;
}

/** What the time column says when the sample cannot price the work yet: a range or Calculating,
 * never a third answer. */
export const NOT_ENOUGH = CALCULATING_FIRST_FILES;

/** What a pass with nothing to do says, as the server says it (`activity_families.UP_TO_DATE`). */
export const UP_TO_DATE = 'Up to date';

/* A time-left window stands alone in its column: so it opens with a capital, as a cell does. */
function standsAlone(window: string): string {
	return window.charAt(0).toUpperCase() + window.slice(1);
}

/** What a sub-task switched off says beside its count: why its files are not in the pass's. */
export const SUB_TASK_OFF = 'Turned off';

/** Where a switched-off pass is switched back on. */
const CHANGE_IN_IMPORTING = 'Turn on in Import tasks';

/** The passes the server declared, each with its state, its range, its bar and its press. */
export function passes(page: JobsPage | null, around: Around = {}): Pass[] {
	const eco = inEcoMode(page);
	return FAMILY_ORDER.flatMap((family) => {
		const declared = page?.families?.[family];
		if (!declared) return [];
		const { outstanding, waiting } = workOf(page, declared);
		const on = declared.on !== false;
		const ready = declared.ready !== false;
		const total = declared.total ?? 0;
		const finished = Math.min(declared.done ?? 0, total);
		const range = rangeOf(declared, eco);
		// Of what waits, the files nothing queued or on its way is about: they start when the task
		// is run.
		const forTask = Math.min(waiting, declared.waiting_for_task ?? 0);
		/* Idle is a pass with nothing it would start by itself: nothing queued or running, and of
		   what waits only files that start when its task is run. It is up to date only with none
		   of those: files waiting for a press are said as the state, whichever read counted them. */
		const idle = outstanding === 0 && waiting <= forTask && !declared.time_unknown;
		const { failed, why } = failureOf(declared, { on, ready, outstanding });
		const { leftOutOf, leftOut, when } = aroundOf(family, declared, around);
		const how = { on, ready, outstanding, idle, failed, waiting, leftOut, when };
		const time = timeLeft(
			declared,
			{ on, ready, idle, outstanding, forTask },
			calculated(declared) ?? range
		);
		// The cell says only Calculating, whatever is being calculated: a reason in it would stand
		// five lines tall in the narrow column, and turn its words over as the reason changes.
		// The reason takes the row's own line.
		const long = time === CALCULATING_FIRST_FILES || time === COUNTING_THE_LIBRARY;
		return [
			{
				id: family,
				title: declared.label,
				now: nowWord(declared, how),
				tone: nowTone({ ...how, reason: declared.reason ?? null }),
				when: long ? CALCULATING : time,
				aside: asideOf(declared, { on, ready }),
				pace: on && ready ? (declared.pace ?? (long ? time : null)) : null,
				settingLink: !on,
				// Done over what wants doing, from the library, so a finished library is full.
				progress: total > 0 ? (finished / total) * 100 : 0,
				done: doneOf(declared, finished, total, outstanding + waiting),
				parts: partsOf(declared),
				task: taskOf(declared),
				runs: declared.runs ?? [],
				paused: declared.paused ?? false,
				moving: outstanding > 0,
				allowed: on && ready,
				why,
				leftOut,
				leftOutOf,
				waitingFor: foldersOf(declared, on && ready)
			}
		];
	});
}

/** The library folders a pass that is allowed to run waits for. */
function foldersOf(
	declared: NonNullable<JobsPage['families']>[string],
	allowed: boolean
): Pass['waitingFor'] {
	return allowed ? (declared.waiting_for ?? []) : [];
}

/** A pass's work outstanding and waiting: the server's own attribution where it gives one. */
function workOf(
	page: JobsPage | null,
	declared: NonNullable<JobsPage['families']>[string]
): { outstanding: number; waiting: number } {
	if (declared.outstanding !== undefined && declared.waiting !== undefined) {
		// A task of a product-carrying kind counts under the family of what it MAKES, so a
		// pressed Smart Search run is Smart Search's work here and not Identify's, whatever its
		// task type is called.
		// Its own task running between two batches of its files is the pass at work, not at rest.
		// Its files, each once: `waiting` counts a file for every part that wants it.
		return {
			outstanding: Math.max(declared.outstanding, declared.running ?? 0),
			waiting: declared.waiting_files ?? declared.waiting
		};
	}
	let outstanding = 0;
	let waiting = 0;
	for (const type of declared.types) {
		const kind = page?.work?.[type];
		if (!kind) continue;
		outstanding += kind.outstanding;
		// `waiting` is counted from the LIBRARY and already includes whatever is queued, so it
		// replaces the queue's number rather than adding to it.
		waiting += kind.waiting ?? Math.ceil(kind.left_units ?? kind.outstanding);
	}
	return { outstanding, waiting };
}

/** The passes that make any of these products: what a stage on Tasks runs. */
function passesMaking(products: readonly string[]): string[] {
	return FAMILY_ORDER.filter((family) =>
		(LEFT_OUT_OF[family] ?? []).some((one) => products.includes(one))
	);
}

function hasWork(page: JobsPage | null, family: string): boolean {
	const declared = page?.families?.[family];
	if (!declared) return false;
	const { outstanding, waiting } = workOf(page, declared);
	return outstanding > 0 || waiting > 0;
}

/**
 * How long a stage on Tasks takes over what its products lack, from the same rows Activity's Time
 * left reads, so the two screens never say two times for one task: the ledger's range for a run
 * going, else the same pricing over what waits. The stage ends with the last of its passes, and
 * while any of them cannot say a range it says what that pass's row says (Calculating, or why it
 * has stopped), as a sentence. A paused pass counts down to nothing: Paused where no other pass
 * of the stage has work. Null
 * before Activity's page is read and while none of the stage's passes has work. A range starts in
 * lower case, a sentence with a capital.
 */
export function stageTime(page: JobsPage | null, products: readonly string[]): string | null {
	if (page === null) return null;
	let low = 0;
	let high = 0;
	let ranged = 0;
	let paused = false;
	for (const family of passesMaking(products)) {
		const declared = page.families?.[family];
		if (!declared || !hasWork(page, family)) continue;
		if (declared.paused) {
			paused = true;
			continue;
		}
		const { quick_seconds: quick, slow_seconds: slow } = declared;
		if (typeof quick !== 'number' || typeof slow !== 'number' || quick > slow) {
			return (
				calculated(declared) ?? declared.reason ?? declared.time_unknown ?? CALCULATING_FIRST_FILES
			);
		}
		low = Math.max(low, quick);
		high = Math.max(high, slow);
		ranged += 1;
	}
	if (ranged > 0) return sayWindow(low, high, inEcoMode(page));
	return paused ? LABELS.paused : null;
}

/** Whether Sift keeps to a share of the device now (eco mode), so every time it says is slower on
 * purpose: stepping back, and turbo mode not pressed. */
function inEcoMode(page: Pick<JobsPage, 'stepping_back' | 'turbo_mode'> | null): boolean {
	return page?.stepping_back === true && page.turbo_mode !== true;
}

/** A `stageTime` answer as a status line says it, before its full stop: "About 12 hours left", "About
 * 12 hours left, slower in eco mode", or the pass's own sentence ("Waiting for Generate"). */
export function sayLeft(said: string): string {
	if (/^[A-Z]/.test(said)) return said.replace(/\.$/, '');
	const eco = `, ${SLOWER_IN_ECO}`;
	const time = said.endsWith(eco) ? said.slice(0, -eco.length) : said;
	return `${time.charAt(0).toUpperCase()}${time.slice(1)} left${time === said ? '' : eco}`;
}

/** The pass's time left as a figure standing alone in its cell. */
function rangeOf(
	declared: {
		quick_seconds?: number | null;
		slow_seconds?: number | null;
	},
	eco = false
): string {
	const said = sayWindow(declared.quick_seconds, declared.slow_seconds, eco);
	return said === NOT_ENOUGH_TO_SAY ? NOT_ENOUGH : standsAlone(said);
}

/** The line under the bar: done of what wants doing. With no count of it, up to date only where
 * nothing is under way or waiting, and nothing before the first count lands. */
function doneOf(
	declared: NonNullable<JobsPage['families']>[string],
	finished: number,
	total: number,
	left: number
): string {
	if (total > 0) return `${grouped(finished)} of ${filesSaid(total)}`;
	return left > 0 || declared.time_unknown === COUNTING_THE_LIBRARY ? '' : UP_TO_DATE;
}

/** A pass's products' left-out files, and the When of the task it runs as: of several tasks,
 * the one they share, or none where they differ. */
function aroundOf(
	family: string,
	declared: NonNullable<JobsPage['families']>[string],
	around: Around
): { leftOutOf: string[]; leftOut: number; when: string | undefined } {
	const count = (one: string) => around.leftOut?.[one] ?? 0;
	const leftOutOf = (LEFT_OUT_OF[family] ?? []).filter((one) => count(one) > 0);
	const runs = declared.runs ?? [];
	const tasks =
		declared.task || runs.length === 0 ? [declared.task || family] : runs.map((run) => run.task);
	const whens = new Set(tasks.map((one) => around.whens?.[one]));
	return {
		leftOutOf,
		leftOut: leftOutOf.reduce((sum, one) => sum + count(one), 0),
		when: whens.size === 1 ? [...whens][0] : undefined
	};
}

/** Calculating, with no clock, while the server is still working out the time; else null. */
function calculated(declared: NonNullable<JobsPage['families']>[string]): string | null {
	return declared.time_unknown === MEASURING ? CALCULATING : null;
}

/** When the work will be done, or nothing where the Status column or `Pass.aside` says why not. */
function timeLeft(
	declared: NonNullable<JobsPage['families']>[string],
	how: { on: boolean; ready: boolean; idle: boolean; outstanding: number; forTask: number },
	range: string
): string {
	if (!how.on) return CHANGE_IN_IMPORTING;
	// Why it can't run is a sentence (`Pass.aside`).
	if (!how.ready) return '';
	// Work nothing queued or held has no time left: the Now column says what starts it.
	const held = declared.reason && declared.reason !== UP_TO_DATE;
	// Held with no time of its own (waiting behind another pass, or put off): the Status column
	// says why, and nothing here counts down to it.
	const timeless = held && !declared.time_unknown && !priced(declared);
	const quiet = (how.outstanding === 0 && !held) || timeless;
	const unknown = declared.time_unknown === MEASURING ? range : declared.time_unknown;
	// Nothing to do, or files only a press starts: the Status column says which, and nothing here
	// counts down to it.
	return how.idle ? '' : (unknown ?? (quiet ? '' : range));
}

/** The sentence said with the time; a switched-off pass says where it is switched on instead. */
function asideOf(
	declared: NonNullable<JobsPage['families']>[string],
	how: { on: boolean; ready: boolean }
): string | null {
	if (!how.on) return null;
	if (!how.ready) return declared.problem ?? WAITING_FOR_RUNTIME;
	return declared.for_task ?? null;
}

/** Whether the server sent a range. */
function priced(declared: {
	quick_seconds?: number | null;
	slow_seconds?: number | null;
}): boolean {
	return typeof declared.quick_seconds === 'number' && typeof declared.slow_seconds === 'number';
}

function failureOf(
	declared: NonNullable<JobsPage['families']>[string],
	how: { on: boolean; ready: boolean; outstanding: number }
): { failed: number; why: string | null } {
	const failed = how.on && how.ready && how.outstanding === 0 ? (declared.failed ?? 0) : 0;
	return { failed, why: failed > 0 ? (declared.last_error ?? null) : null };
}

/** The parts a row draws on their own lines: two or more, or none. See `Pass.parts`. */
function partsOf(declared: NonNullable<JobsPage['families']>[string]): PassPart[] {
	const counted = (declared.parts ?? []).filter((part) => part.total > 0);
	if (counted.length < 2) return [];
	return counted.map((part) => {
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

interface How {
	on: boolean;
	ready: boolean;
	outstanding: number;
	idle: boolean;
	failed: number;
	waiting: number;
	leftOut: number;
	/** The task's When (`work`, `quiet`, `press`), where the task list has said and the pass's
	 * tasks agree. */
	when?: string;
}

/** A running STATUS, in the In progress chip's own word (`Badge`'s `running`): "In progress", or
 * "12 in progress" where several run together. */
function inProgress(together: number): string {
	return together > 1
		? `${together.toLocaleString()} ${LABELS.running.toLowerCase()}`
		: LABELS.running;
}

/** The chip the "Now" column draws for a tone: up to date is Done's, waiting on something is
 * Blocked's, work under way is the In progress chip the job rows under it wear, and anything
 * else is quiet. */
export function nowState(tone: PassTone): BadgeState {
	if (tone === 'good') return 'done';
	if (tone === 'warn') return 'blocked';
	if (tone === 'accent') return 'running';
	return 'queued';
}

/** The word in the "Now" column. Switched off first, then whether it can run here at all. */
function nowWord(declared: JobsPage['families'][string], how: How): string {
	if (!how.on) return SUB_TASK_OFF;
	// Why it can't run is the Time left column's sentence; the person must act, so it is Blocked.
	if (!how.ready) return LABELS.blocked;
	if (declared.reason && declared.reason !== UP_TO_DATE) return declared.reason.replace(/\.$/, '');
	if (how.outstanding > 0) return inProgress(declared.running ?? 0);
	if (how.failed > 0) return failedWord(how.failed);
	if (how.idle && how.waiting === 0) return UP_TO_DATE;
	/* Nothing on its way is about these files, so of the Whens only a press's says what starts
	   them: under any other they are counted, and no import or quiet hour is promised. */
	if (how.idle) {
		const starts = how.when === 'press' ? how.when : undefined;
		return COPY.waiting(how.waiting, starts) ?? LABELS.queued;
	}
	// Nothing under way: what is queued, and by its When what starts it.
	return COPY.waiting(how.waiting, how.when) ?? LABELS.queued;
}

function nowTone(how: How & { reason: string | null }): PassTone {
	if (!how.on) return 'plain';
	if (!how.ready) return 'warn';
	/* Work that is held (for quiet hours, or the night window) is outstanding and not running,
	   and the word beside it says so; the running colour under "Waiting for quiet hours" would
	   say the opposite of its own word. */
	if (how.outstanding > 0 && how.reason && how.reason !== UP_TO_DATE) return 'warn';
	if (how.outstanding > 0) return 'accent';
	if (how.failed > 0) return 'warn';
	const held = Boolean(how.reason && how.reason !== UP_TO_DATE);
	// Held with nothing waiting (paused) is not up to date: the tick would contradict its word.
	if (how.idle && !held) return how.waiting === 0 ? 'good' : 'plain';
	return held ? 'warn' : 'plain';
}

/* ---------------------------------------------------------------------------------------------
 * THE HOUSEKEEPING, drawn beside the passes with the same four columns. */

export type ChoreView = {
	id: string;
	title: string;
	now: string;
	tone: PassTone;
	when: string;
	last: string;
	/** Why the last run failed, in its job row's own first line, or null for one that did not. */
	why: string | null;
	task: string | null;
};

export function chores(page: JobsPage | null, now: number): ChoreView[] {
	return (page?.housekeeping ?? []).map((one) => {
		const running = one.running > 0;
		const failed = one.failed > 0 && one.outstanding === 0;
		/* Why it is not running, in the server's sentence: "Waiting for quiet hours.", or, with
		   nothing of it waiting, "Paused." */
		const held = !running && one.reason ? one.reason : null;
		const timeless = held !== null && !priced(one);
		return {
			id: one.job_type,
			title: one.label,
			now: running
				? inProgress(one.running)
				: held
					? held.replace(/\.$/, '')
					: failed
						? failedWord(one.failed)
						: one.outstanding > 0
							? LABELS.queued
							: UP_TO_DATE,
			tone: running ? 'accent' : failed || held ? 'warn' : one.outstanding > 0 ? 'plain' : 'good',
			/* Running and waiting on somebody (a swap, before the other side is there): the
			   server's words for it, rather than a time that nothing is counting down. */
			when:
				one.outstanding > 0 && !timeless ? (running && one.reason ? one.reason : rangeOf(one)) : '',
			last: lastRun(one, now),
			why: one.last_state === 'failed' ? (one.last_error ?? null) : null,
			task: taskOf(one)
		};
	});
}

function failedWord(failed: number): string {
	return `${grouped(failed)} ${failed === 1 ? 'run' : 'runs'} failed`;
}

/** The last column: when this last ran and how it went, or that it never has. */
function lastRun(one: JobsPage['housekeeping'][number], now: number): string {
	if (one.last_started_at === null || one.last_started_at === undefined) return 'Never';
	const when = sayAgo(one.last_started_at, now);
	if (one.last_state === 'running') return `${LABELS.running}, started ${when}`;
	if (one.last_state !== 'done') return standsAlone(`${when}, ${one.last_state ?? 'canceled'}`);
	const took = one.last_seconds;
	return standsAlone(
		took === null || took === undefined ? when : `${when}, ${sayDuration(took) ?? ''}`.trim()
	);
}
