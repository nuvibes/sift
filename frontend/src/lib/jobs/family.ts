import type { components } from '$lib/api/schema';
import { SLOWER_IN_ECO } from '$lib/shell/when';
import { CALCULATING, CALCULATING_FIRST_FILES, COUNTING_THE_LIBRARY } from './calculating';
import {
	endSaid,
	joined,
	stateOf,
	UP_TO_DATE,
	wholeEnd,
	type TaskRecord,
	type Tone
} from './standing';
import { leftOf } from './left';
import type { HistoryPiece } from '$lib/components/common/history';
import { pieceOf, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { type BadgeState } from '$lib/components/common/Badge.svelte';
import { COPY } from './JobsScreen.search';
import { counted as grouped, filesSaid } from '$lib/entity/entity-counts';

/* ONE ROW PER FAMILY, and what the row says about the work folded under it. */

export type Job = components['schemas']['JobView'];
export type JobsPage = components['schemas']['JobsPage'];
export type Steps = components['schemas']['StepSummary'];
export type StepsPage = components['schemas']['StepsOfJob'];
export type RunPress = components['schemas']['RunPress'];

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
	return steps.at_least && value >= steps.cap
		? `${steps.cap.toLocaleString()}+`
		: value.toLocaleString();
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

/** Timed tasks' next runs, waiting for their moment: in the list's counts, and no work to finish. */
export function placedForLater(page: JobsPage | null): number {
	if (!page?.runs) return 0;
	return Math.max(0, toFinish(page.tallies ?? {}) - page.runs.unfinished);
}

/** The runs still to finish (`tallies`), and the rows they fold (`counts`) where those are more:
 * "3 runs still to finish, 219,848 with their steps". */
function stepsToFinish(page: JobsPage | null, folded: boolean): string | null {
	if (!page || !folded) return null;
	const placed = placedForLater(page);
	const tasks = toFinish(page.tallies ?? {}) - placed;
	const rows = toFinish(page.counts) - placed;
	if (tasks === 0) return null;
	return pile(
		Math.max(rows, tasks),
		tasks,
		tasks === 1 ? 'run still to finish' : 'runs still to finish'
	);
}

/** Said over the table: what is still to finish, and what failed (one run by its task and what it
 * was on, more counted), so a failure is never left to be scrolled to. Empty when there is neither. */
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

/** One of the long passes, as the line over a wall says it. */
export interface Pass {
	/** The family's key on the wire. */
	id: string;
	title: string;
	/** Its state's word. */
	now: string;
	/** When all of its work ends, or nothing where nothing counts down. */
	when: string;
	/** What sets the pace, or the long Calculating sentence. */
	pace: string | null;
	record: TaskRecord;
}

/* A time-left window stands alone in its column: so it opens with a capital, as a cell does. */
function standsAlone(window: string): string {
	return window.charAt(0).toUpperCase() + window.slice(1);
}

/** The passes the server declared, each as its record says it. `now` is the moment read against. */
export function passes(page: JobsPage | null, now = 0): Pass[] {
	const eco = inEcoMode(page);
	return FAMILY_ORDER.flatMap((id) => {
		const declared = page?.families?.[id];
		if (!declared) return [];
		const { record, label: title } = declared;
		const time = endSaid(wholeEnd(record), eco) ?? '';
		const long = time === CALCULATING_FIRST_FILES || time === COUNTING_THE_LIBRARY;
		return [
			{
				...{ id, title, record, now: stateOf(record, now, true).word },
				when: long ? CALCULATING : standsAlone(time),
				pace: record.state === 'off' ? null : (declared.pace ?? (long ? time : null))
			}
		];
	});
}

/** What starts the files nothing is queued for: apart from the state, which is short enough to
 * read whole in its chip, and never said of files that have a task. */
export function startsSaid(
	record: TaskRecord,
	when: string | undefined,
	eco: boolean
): string | null {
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

/** The same of a task priced in several pieces: the parts each time is of, by name. */
export function partsTake(record: TaskRecord, parts: readonly string[]): string | null {
	const about = endSaid(record.would_take);
	return about ? COPY.partsTake(joined(parts), parts.length > 1, about) : null;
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

/** The chip the "Now" column draws for a tone: up to date is Done's, waiting on something is
 * Blocked's, work under way is the In progress chip the job rows under it wear, and anything
 * else is quiet. */
export function nowState(tone: Tone): BadgeState {
	if (tone === 'good') return 'done';
	if (tone === 'warn') return 'blocked';
	if (tone === 'accent') return 'running';
	return 'queued';
}

/** The work outside the passes, as the line over a wall says it. */
export type ChoreView = Omit<Pass, 'pace'>;

export function chores(page: JobsPage | null, now: number): ChoreView[] {
	return (page?.housekeeping ?? []).map(({ job_type: id, label: title, record }) => ({
		...{ id, title, record, now: stateOf(record, now, false).word },
		when: standsAlone(endSaid(record.ends) ?? '')
	}));
}
