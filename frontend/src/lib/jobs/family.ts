import type { components } from '$lib/api/schema';
import { SLOWER_IN_ECO } from '$lib/shell/when';
import { ESTIMATING, ESTIMATING_FIRST_FILES, COUNTING_THE_LIBRARY } from './estimating';
import { endSaid, joined, stateOf, UP_TO_DATE, type TaskRecord, type Tone } from './standing';
import { leftOf } from './left';
import type { HistoryPiece } from '$lib/components/common/history';
import { pieceOf, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { type BadgeState } from '$lib/components/common/Badge.svelte';
import { COPY } from './JobsScreen.search';
import { counted as grouped, filesSaid } from '$lib/entity/entity-counts';

export type Job = components['schemas']['JobView'];
export type JobsPage = components['schemas']['JobsPage'];
export type Steps = components['schemas']['StepSummary'];
export type StepsPage = components['schemas']['StepsOfJob'];
export type RunPress = components['schemas']['RunPress'];

export function pile(rows: number, listed: number | undefined, word = ''): string {
	const said = `${rows.toLocaleString()}${word ? ` ${word}` : ''}`;
	if (listed === undefined || listed === rows) return said;
	return `${listed.toLocaleString()}${word ? ` ${word}` : ''}, ${rows.toLocaleString()} with their steps`;
}

const STEP_ORDER = ['done', 'failed', 'running', 'paused', 'blocked', 'queued', 'canceled'];

function counted(value: number, steps: Steps): string {
	return steps.at_least && value >= steps.cap
		? `${steps.cap.toLocaleString()}+`
		: value.toLocaleString();
}

export function stepsLine(steps: Steps | null | undefined): string | null {
	if (!steps || steps.count === 0) return null;
	const noun = steps.count === 1 && !steps.at_least ? 'step' : 'steps';
	const parts = STEP_ORDER.filter((state) => (steps.by_state[state] ?? 0) > 0).map(
		(state) => `${counted(steps.by_state[state], steps)} ${state}`
	);
	for (const [state, many] of Object.entries(steps.by_state)) {
		if (!STEP_ORDER.includes(state) && many > 0) parts.push(`${counted(many, steps)} ${state}`);
	}
	const head = `${counted(steps.count, steps)} ${noun}`;
	return parts.length > 0 ? `${head}: ${parts.join(', ')}` : head;
}

export function shownState(job: Job): Job['state'] {
	return job.steps?.state ?? job.state;
}

const TO_FINISH = ['queued', 'running', 'blocked', 'paused'];

function toFinish(by: Record<string, number>): number {
	return TO_FINISH.reduce((sum, state) => sum + (by[state] ?? 0), 0);
}

export function stepsLeft(steps: Steps | null | undefined): number {
	return steps ? toFinish(steps.by_state) : 0;
}

export function placedForLater(page: JobsPage | null): number {
	if (!page?.runs) return 0;
	return Math.max(0, toFinish(page.tallies ?? {}) - page.runs.unfinished);
}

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

export function subjectPiece(
	task: components['schemas']['NamedTask'],
	subject: string
): ToastPiece {
	return task.subject_kind && task.subject_id
		? thing(task.subject_kind, task.subject_id, subject)
		: { text: subject };
}

const FAMILY_ORDER = ['scan', 'generate', 'fingerprint', 'identify', 'semantic'];

export interface Pass {
	id: string;
	title: string;
	now: string;
	when: string;
	pace: string | null;
	record: TaskRecord;
}

function standsAlone(window: string): string {
	return window.charAt(0).toUpperCase() + window.slice(1);
}

export function passes(page: JobsPage | null, now = 0): Pass[] {
	const eco = inEcoMode(page);
	return FAMILY_ORDER.flatMap((id) => {
		const declared = page?.families?.[id];
		if (!declared) return [];
		const { record, label: title } = declared;
		const time = endSaid(record.ends, eco) ?? '';
		const long = time === ESTIMATING_FIRST_FILES || time === COUNTING_THE_LIBRARY;
		return [
			{
				...{ id, title, record, now: stateOf(record, now, true).word },
				when: long ? ESTIMATING : standsAlone(time),
				pace: record.state === 'off' ? null : (declared.pace ?? (long ? time : null))
			}
		];
	});
}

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

export function takesSaid(record: TaskRecord, eco: boolean): string | null {
	const about = endSaid(record.would_take, eco);
	return about ? COPY.takes(about) : null;
}

export function partsTake(record: TaskRecord, parts: readonly string[]): string | null {
	const about = endSaid(record.would_take);
	return about ? COPY.partsTake(joined(parts), parts.length > 1, about) : null;
}

export function passTime(page: JobsPage | null, family: string): string | null {
	const record = page?.families?.[family]?.record;
	return record ? endSaid(record.ends, inEcoMode(page)) || null : null;
}

export function inEcoMode(page: Pick<JobsPage, 'stepping_back' | 'turbo_mode'> | null): boolean {
	return page?.stepping_back === true && page.turbo_mode !== true;
}

export function sayLeft(said: string): string {
	if (/^[A-Z]/.test(said)) return said.replace(/\.$/, '');
	const eco = `, ${SLOWER_IN_ECO}`;
	const time = said.endsWith(eco) ? said.slice(0, -eco.length) : said;
	return `${time.charAt(0).toUpperCase()}${time.slice(1)} left${time === said ? '' : eco}`;
}

export function doneOf(family: string, record: TaskRecord): string {
	const counting = record.ends?.unknown === 'counting';
	if (family === 'scan' && counting && record.done > 0)
		return COPY.reading(record.done, leftOf(record));
	if (record.total > 0) return `${grouped(record.done)} of ${filesSaid(record.total)}`;
	return record.state === 'idle' ? UP_TO_DATE : '';
}

export function nowState(tone: Tone): BadgeState {
	if (tone === 'good') return 'done';
	if (tone === 'warn') return 'blocked';
	if (tone === 'accent') return 'running';
	return 'queued';
}

export type ChoreView = Omit<Pass, 'pace'>;

export function chores(page: JobsPage | null, now: number): ChoreView[] {
	return (page?.housekeeping ?? []).map(({ job_type: id, label: title, record }) => ({
		...{ id, title, record, now: stateOf(record, now, false).word },
		when: standsAlone(endSaid(record.ends) ?? '')
	}));
}
