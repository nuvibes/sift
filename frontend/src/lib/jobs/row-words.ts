import type { components } from '$lib/api/schema';
import type { BadgeState } from '$lib/components/common/Badge.svelte';
import type { HistoryPiece } from '$lib/components/common/history';
import { pieceOf, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { toasts } from '$lib/shell/toasts.svelte';
import { stepsLeft, subjectPiece, type Job } from './family';
import { COPY } from './JobsScreen.search';
import { startsIn } from './labels';
import { LABELS } from '$lib/components/common/Badge.svelte';
import { LATER_CHIP, type Chip } from './standing';
import type { Count } from './task-table';

/* The words on a row of the queue. */

/* A row about its own file or folder is titled by it (the server's name, so a renamed file reads
   by its name now); any other is titled by what it does. */
export function subjectOf(job: Job): string {
	return job.subject ?? job.name;
}

/** The file a finished row opens: its own. */
export function fileOf(job: Job): string | null {
	return job.subject_id ?? null;
}

/** Why a row failed, in one line with the file it was on: its family's newest failure on a
 *  folded row, its own reason on any other. */
export function whyOf(job: Job): string | null {
	const failure = job.steps?.failure;
	if (failure) {
		const on = failure.subject ? ` on ${failure.subject}` : '';
		const tries = failure.attempts > 1 ? ` (tried ${failure.attempts} times)` : '';
		return `${failure.name} failed${on}${tries}: ${failure.reason}`;
	}
	return job.reason ?? job.error ?? null;
}

/** Whether a row says its note: while it runs or is paused, and once it is done or canceled, where
 * it is what the task did. The server drops a running task's note as it is canceled. */
function saysItsNote(job: Job): boolean {
	return ['running', 'paused', 'done', 'canceled'].includes(job.state);
}

/** The second line: what is being done, a running or ended job's note, and on a folded row what is
 * under it, a middle dot between. A row that is Done no longer says what it was doing. */
export function doingOf(job: Job, steps: string | null): string | null {
	const doing = job.subject
		? job.state === 'done'
			? null
			: job.name
		: (job.steps?.subject ?? null);
	const note = saysItsNote(job) ? job.note : null;
	const said = [doing, note, steps].filter((one): one is string => Boolean(one));
	return said.length > 0 ? said.join(' \u00b7 ') : null;
}

/** The second line with its note as pieces, where the note names a file or a folder to link. */
export function doingPieces(job: Job, steps: string | null): readonly HistoryPiece[] {
	const note = saysItsNote(job) ? (job.names?.note ?? []) : [];
	if (note.length === 0) return [];
	const before = doingOf({ ...job, note: null }, null);
	return [
		...(before ? [pieceOf(`${before} \u00b7 `)] : []),
		...note,
		...(steps ? [pieceOf(` \u00b7 ${steps}`)] : [])
	];
}

/* What a cancel calls off: a folded row's steps as the server counted them. */
export function consequenceFor(job: Job): string {
	if (job.type === 'performance_benchmark')
		return "The tasks the benchmark paused start again, and the last benchmark's result stays. You can run the benchmark again afterwards.";
	const kids = stepsLeft(job.steps);
	const work = kids === 1 ? '1 task' : `${kids.toLocaleString()} tasks`;
	return kids > 0
		? `This also cancels the ${work} this task started and hasn't finished. Work already done is kept, and you can run the task again afterwards.`
		: 'Work already done is kept, and you can run the task again afterwards.';
}

/** One task by what it does and what it was about, that a link to it: "The failed task "Reading
 * file" on clip.mp4". The file is left out where it is in Hidden, or there is none. */
export function oneTask(
	task: components['schemas']['NamedTask'] | null | undefined,
	was = ''
): (string | ToastPiece)[] {
	if (!task) return [`One ${was}task`];
	const named = `The ${was}task \u201c${task.name}\u201d`;
	return task.subject ? [`${named} on `, subjectPiece(task, task.subject)] : [named];
}

/* A run that did what it was asked says its state alone; these say how it ended instead. */
const ENDED: Record<components['schemas']['Ending'], { state: BadgeState; label: string }> = {
	partly: { state: 'blocked', label: 'Partly done' },
	nothing_to_do: { state: 'skipped', label: 'Up to date' },
	no_longer_applies: { state: 'skipped', label: 'No longer needed' }
};

/** When a waiting row starts, where that is an hour that stays; else what it waits for is a
 * sentence of its own (`waitsFor`). */
export function startsSaid(later: components['schemas']['Later'], now: number): string | null {
	if (later.why !== 'schedule' && later.why !== 'quiet_hours') return null;
	const said = startsIn(later.at, now)?.replace(/^starts /, '');
	return said ? said.charAt(0).toUpperCase() + said.slice(1) : null;
}

/** What a waiting row waits for, where it is no hour. */
export function waitsFor(job: Job): string | null {
	return job.later && startsSaid(job.later, 0) === null ? job.later.said : null;
}

/** How far a run is: of the steps it started, or of its own one. */
export function countOf(job: Job, state: Job['state']): Count | null {
	const { steps } = job;
	if (steps && steps.count > 0) {
		const left = stepsLeft(steps);
		if (steps.at_least) return { said: COPY.all.steps(steps.cap, true), share: left ? null : 100 };
		const done = steps.count - left;
		if (left === 0) return { said: COPY.all.steps(steps.count) };
		return {
			said: `${counted(done)} of ${COPY.all.steps(steps.count)}`,
			share: (done / steps.count) * 100
		};
	}
	const share = Math.round(job.progress * 100);
	// Paused part way, it stands where it stopped.
	if (state === 'paused' && share > 0) return { said: `${share}%`, share };
	if (state !== 'running') return null;
	return share > 0 ? { said: `${share}%`, share } : { said: '', share: null };
}

/** What a cancel took. None is a real answer: the runs can finish while the question is open. */
export function sayCanceled(count: number, task: Parameters<typeof oneTask>[0]): void {
	if (count === 0) {
		toasts.show('There were no tasks left to cancel');
		return;
	}
	toasts.show(
		count === 1 ? [...oneTask(task), ' was canceled'] : `${counted(count)} tasks were canceled`,
		{ tone: 'success' }
	);
}

/** The chip a row wears: its state, how a finished run ended, or what a queued one waits for. */
export function chipOf(job: Job, state: Job['state']): Chip {
	if (state === 'done' && job.ending) {
		const { state: mark, label } = ENDED[job.ending];
		return { state: mark, word: label };
	}
	const word = state === 'queued' && job.later ? LATER_CHIP[job.later.why] : LABELS[state];
	return { state, word };
}
