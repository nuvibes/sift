import type { components } from '$lib/api/schema';
import type { BadgeState } from '$lib/components/common/Badge.svelte';
import type { HistoryPiece } from '$lib/components/common/history';
import { pieceOf, type ToastPiece } from '$lib/components/common/toast-pieces';
import { stepsLeft, subjectPiece, type Job } from './family';
import { startsIn } from './labels';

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

/** Whether a row says its note: while it runs, and once it is done or canceled, where it is what
 * the task did. The server drops a running task's note as it is canceled. */
function saysItsNote(job: Job): boolean {
	return job.state === 'running' || job.state === 'done' || job.state === 'canceled';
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

/* A queued run with a moment of its own is waiting for that, and not in the line. */
const LATER: Record<components['schemas']['LaterFor'], string> = {
	schedule: 'Scheduled',
	quiet_hours: 'Scheduled',
	settling: 'Waiting for changes',
	put_off: 'Put off'
};

/** When a waiting row starts, where that is an hour that stays, or else what it waits for. */
export function startsSaid(later: components['schemas']['Later'], now: number): string | null {
	const stays = later.why === 'schedule' || later.why === 'quiet_hours';
	return stays ? startsIn(later.at, now) : later.said.replace(/\.$/, '');
}

/** The chip a row wears: its state, how a finished run ended, or what a queued one waits for. */
export function chipOf(job: Job, state: Job['state']): { state: BadgeState; label?: string } {
	if (state === 'done' && job.ending) return ENDED[job.ending];
	if (state === 'queued' && job.later) return { state, label: LATER[job.later.why] };
	return { state };
}
