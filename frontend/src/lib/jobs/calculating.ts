/*
 * What Time left says while a pass is still working out its time: "Calculating:" and how long until
 * it can say one. The server sends the seconds until a figure is due (`calculating_seconds`) and
 * never a later moment than it sent before; this counts them down between reads, and keeps the
 * moment it was given, so a slower read does not push it back.
 */

import { clock } from '$lib/shell/duration';

/** The server's word for a time still being worked out (`kernel/jobs/time_left.py` `MEASURING`). */
export const MEASURING = 'Measuring.';

/** The server's words while it counts what each pass has left, the first time after a start
 * (`slices/media_jobs/activity_families.py` `CALCULATING_THE_COUNT`): no count is known yet. */
export const COUNTING_THE_LIBRARY = 'Calculating: counting the library';

/** While nothing has finished yet, so nothing can say how long until a figure. */
export const CALCULATING_FIRST_FILES = 'Calculating: waiting for the first files to finish';

const due = new Map<string, number>();

/** The moment a row's figure is due, in unix seconds: never later than it was, forgotten with it. */
export function dueAt(row: string, seconds: number | null | undefined, now: number): number | null {
	if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) {
		due.delete(row);
		return null;
	}
	const said = now + Math.max(0, seconds);
	const was = due.get(row);
	const kept = was === undefined ? said : Math.min(was, said);
	due.set(row, kept);
	return kept;
}

/** A row that has its time again starts afresh the next time it calculates. */
export function forget(row: string): void {
	due.delete(row);
}

/** "Calculating: 1:05", counted down to the second. */
export function sayCalculating(left: number | null): string {
	if (left === null) return CALCULATING_FIRST_FILES;
	return `Calculating: ${clock(Math.max(0, Math.ceil(left)))}`;
}
