import type { components } from '$lib/api/schema';
import { exactly, sayAgo } from '$lib/shell/when';

export type RunOnRecord = Pick<components['schemas']['LastRunView'], 'ended_at'> &
	Partial<Pick<components['schemas']['LastRunView'], 'outcome' | 'said'>>;

export interface RunWords {
	ran: (when: string) => string;
	failed: (when: string) => string;
	canceled: (when: string) => string;
}

export function runWords(subject = 'This task'): RunWords {
	return {
		ran: (when) => `${subject} ran ${when}.`,
		failed: (when) => `${subject} stopped with a problem ${when}.`,
		canceled: (when) => `${subject} was canceled ${when}.`
	};
}

export function sayRun(run: RunOnRecord, words: RunWords, now: number): string {
	const when = sayAgo(run.ended_at, now);
	if (run.outcome === 'failed') return words.failed(when);
	if (run.outcome === 'canceled') return words.canceled(when);
	return words.ran(when);
}

function finishedItsWork(run: RunOnRecord): boolean {
	return !run.outcome || (run.outcome !== 'failed' && run.outcome !== 'canceled');
}

export function lineSaid(run: RunOnRecord): string | null {
	return finishedItsWork(run) && run.said ? run.said : null;
}

export function hoverSaid(run: RunOnRecord): string {
	const moment = exactly(run.ended_at);
	return !finishedItsWork(run) && run.said ? `${moment}. ${run.said}` : moment;
}
