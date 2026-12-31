import type { components } from '$lib/api/schema';
import type { BadgeState } from '$lib/components/common/Badge.svelte';
import type { HistoryPiece } from '$lib/components/common/history';
import { pieceOf, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { toasts } from '$lib/shell/toasts.svelte';
import { shownState, stepsLeft, subjectPiece, type Job, type JobsPage } from './family';
import { COPY } from './JobsScreen.search';
import { startsIn } from './labels';
import { LABELS } from '$lib/components/common/Badge.svelte';
import type { Took } from './queue.svelte';
import { heldSaid, LATER_CHIP, type Chip } from './standing';
import type { Count } from './task-table';

/* The words on a row of the queue. */

const BENCHMARK = 'performance_benchmark';

/** The file or folder a row is about, or null. The benchmark is about the computer, whichever new
 * folder it runs for: named by that folder alone, it read as the folder's own scan. */
export function aboutOf(job: Job): string | null {
	return job.type === BENCHMARK ? null : (job.subject ?? null);
}

/* A row about its own file or folder is titled by it (the server's name, so a renamed file reads
   by its name now); any other is titled by what it does. */
export function subjectOf(job: Job): string {
	return aboutOf(job) ?? job.name;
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
	// One a pause of everything holds is still queued on its own row, with what it had done.
	const paused = shownState(job) === 'paused';
	return paused || ['running', 'paused', 'done', 'canceled'].includes(job.state);
}

/** The second line: what is being done, a running or ended job's note, and on a folded row what is
 * under it, a middle dot between. A row that is Done no longer says what it was doing. */
export function doingOf(job: Job, steps: string | null): string | null {
	const doing = aboutOf(job)
		? job.state === 'done'
			? null
			: job.name
		: job.type === BENCHMARK
			? null
			: (job.steps?.subject ?? null);
	const note = saysItsNote(job) ? job.note : null;
	const said = [doing, note, steps].filter((one): one is string => Boolean(one));
	return said.length > 0 ? said.map(beforeDot).join(' \u00b7 ') : null;
}

/* A sentence with a middle dot after it ends in the dot, not in a full stop and a dot. */
function beforeDot(said: string, at: number, all: readonly unknown[]): string {
	return at < all.length - 1 ? said.replace(/\.$/, '') : said;
}

/** The second line with its note as pieces, where the note names a file or a folder to link. */
export function doingPieces(job: Job, steps: string | null): readonly HistoryPiece[] {
	const note = saysItsNote(job) ? (job.names?.note ?? []) : [];
	if (note.length === 0) return [];
	const before = doingOf({ ...job, note: null }, null);
	const last = note[note.length - 1];
	return [
		...(before ? [pieceOf(`${before} \u00b7 `)] : []),
		...note.slice(0, -1),
		steps ? { ...last, text: beforeDot(last.text, 0, [last, steps]) } : last,
		...(steps ? [pieceOf(` \u00b7 ${steps}`)] : [])
	];
}

/* What a cancel calls off: a folded row's steps as the server counted them. */
export function consequenceFor(job: Job): string {
	if (job.type === BENCHMARK)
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

/** What a waiting row waits for, where it is no hour: `held`, what holds every run now. */
export function waitsFor(job: Job, held: string | null = null): string | null {
	if (held && stillFor(job)) return `${held}.`;
	return job.later && startsSaid(job.later, 0) === null ? job.later.said : null;
}

/* A run with work left and none of it in hand: what the benchmark holds back, and never itself. */
function stillFor(job: Job): boolean {
	const by = job.steps?.by_state ?? {};
	const over = ['done', 'failed', 'canceled'].includes(job.steps?.state ?? job.state);
	return job.type !== BENCHMARK && job.state !== 'running' && !by.running && !over;
}

/** What the page says holds every run now, or null: the check of the database after a start, or the
 * benchmark, which runs alone. */
export function heldNow(page: JobsPage | null): string | null {
	if (page?.checking_database)
		return heldSaid({ by: 'database_check', opens: null, tasks: [], room: null });
	const held = Object.values(page?.families ?? {}).map((one) => one.record.held);
	const benchmark = held.find((one) => one?.by === 'benchmark');
	return benchmark ? heldSaid(benchmark) : null;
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

/** What a cancel took, in the runs the page counts, or by the name of the row it was pressed on.
 * None is a real answer: the runs can finish while the question is open. */
export function sayCanceled({ count, task }: Took, row?: string): void {
	if (count === 0) {
		toasts.show('There were no tasks left to cancel');
		return;
	}
	const named = oneTask(
		row ? { name: row, subject: null, subject_kind: null, subject_id: null } : task
	);
	toasts.show(
		row || count === 1 ? [...named, ' was canceled'] : `${counted(count)} runs were canceled`,
		{
			tone: 'success'
		}
	);
}

/** The chip a row wears: its state, how a finished run ended, or what a queued one waits for. */
export function chipOf(job: Job, state: Job['state'], held: string | null = null): Chip {
	if (job.pausing) return { state: 'paused', word: COPY.chip.pausing };
	if (held && stillFor(job)) return { state: 'paused', word: LABELS.paused };
	if (state === 'done' && job.ending) {
		const { state: mark, label } = ENDED[job.ending];
		return { state: mark, word: label };
	}
	const word = state === 'queued' && job.later ? LATER_CHIP[job.later.why] : LABELS[state];
	return { state, word };
}
