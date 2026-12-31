// SPDX-License-Identifier: AGPL-3.0-or-later
/* The words for how a task stands: a lookup from the server's record (`kernel/jobs/task_state.py`)
 * to what the screen says. Nothing here decides a state. Every table is keyed by an enumeration of
 * the server's, so a value with no words fails the type check. */

import type { components } from '$lib/api/schema';
import { LABELS, type BadgeState } from '$lib/components/common/Badge.svelte';
import { counted } from '$lib/entity/entity-counts';
import { clockHour, NOT_ENOUGH_TO_SAY, sayAgo, sayWhen, sayWindow } from '$lib/shell/when';
import { CALCULATING, CALCULATING_FIRST_FILES, COUNTING_THE_LIBRARY } from './calculating';
import { COPY } from './JobsScreen.search';
import { sayDuration } from './labels';
import { leftOf } from './left';

type Schemas = components['schemas'];
export type TaskRecord = Schemas['TaskRecord'];
type Doing = Schemas['Doing'];
type Held = Schemas['HeldWork'];
type Later = Schemas['Later'];
type Ends = Schemas['Ends'];

/** The tone of a state's word, in the shared Badge/pill vocabulary. */
export type Tone = 'good' | 'warn' | 'accent' | 'plain';

/** What a task with nothing to do says. */
export const UP_TO_DATE = 'Up to date';

/** What a task counted in runs says before its first: nothing says it has nothing to do. */
const NOT_RUN_YET = 'Not run yet';

/** What a task or a sub-task switched off says. */
export const TURNED_OFF = 'Turned off';

/** Names said as "A", "A and B", "A, B and C", and past three the rest counted. */
export function joined(names: readonly string[]): string {
	if (names.length < 2) return names[0] ?? '';
	if (names.length > 3)
		return `${names.slice(0, 2).join(', ')} and ${counted(names.length - 2)} more`;
	return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

function untilQuiet({ opens }: Held): string {
	return opens
		? `Waiting for quiet hours, which begin at ${clockHour(opens)}`
		: 'Waiting for quiet hours';
}

/** What holds waiting work back. */
const HELD: Record<Schemas['HeldBy'], (held: Held) => string> = {
	paused: () => LABELS.paused,
	quiet_hours: untilQuiet,
	window: untilQuiet,
	benchmark: () => 'Paused while Sift runs the benchmark',
	database_check: () => 'Paused while Sift checks the database',
	no_room: ({ room }) =>
		room ? `Blocked: less than ${room} free on the disk Sift works on` : LABELS.blocked,
	password: () => 'Blocked: enter your password to continue',
	other_tasks: ({ tasks }) => `Waiting for ${joined(tasks)}`
};

/** What work with a moment of its own waits for. A schedule's is a time; what waits for the
 * library to go quiet has none to count down to, since the moment moves while changes go on. */
const LATER: Record<Schemas['LaterFor'], (later: Later, now: number) => string> = {
	schedule: ({ at }, now) => `Starts ${sayWhen(at, now)}`,
	quiet_hours: ({ at }, now) => `Starts ${sayWhen(at, now)}`,
	settling: () => 'Waiting for changes to the library to finish',
	put_off: ({ said, folders }) =>
		folders.length > 0
			? `Waiting for ${joined(folders.map((one) => one.name))} to answer`
			: said.replace(/\.$/, '')
};

/** Why nothing can say when the work ends. Empty where that is no answer anybody waits for. */
const NO_END: Record<Schemas['NoEnd'], string> = {
	counting: COUNTING_THE_LIBRARY,
	first_files: CALCULATING_FIRST_FILES,
	measuring: CALCULATING,
	stalled: 'Waiting for other work',
	a_person: 'Waiting for the other person',
	not_priced: ''
};

/** How a run ended, for a line that names no other: when, and how long a finished one took. */
const ENDED: Record<Schemas['Outcome'], (when: string, took: string | null) => string> = {
	done: (when, took) => (took ? `${when}, ${took}` : when),
	partly: (when) => `${when}, with some work left`,
	nothing_to_do: (when) => `${when}, with nothing to do`,
	no_longer_applies: (when) => `${when}, no longer needed`,
	failed: (when) => `${when}, failed`,
	canceled: (when) => `${when}, canceled`
};

/** A running STATUS, in the In progress chip's own word (`Badge`'s `running`): "In progress", or
 * "12 in progress" where several run together. */
function inProgress(together: number): string {
	return together > 1 ? `${counted(together)} ${LABELS.running.toLowerCase()}` : LABELS.running;
}

function failedRuns(runs: number): string {
	return `${counted(runs)} ${runs === 1 ? 'run' : 'runs'} failed`;
}

/** The state's word, its colour and what the state means, each state's in one place. */
const STATES: Record<
	Doing,
	(record: TaskRecord, now: number, pass: boolean) => { word: string; tone: Tone; hint: string }
> = {
	working: ({ running }) => ({
		word: inProgress(running),
		tone: 'accent',
		hint: COPY.stateHint.working
	}),
	due: () => ({ word: LABELS.queued, tone: 'plain', hint: COPY.stateHint.due }),
	later: ({ later }, now) => ({
		word: later ? LATER[later.why](later, now) : LABELS.queued,
		tone: later?.why === 'put_off' ? 'warn' : 'plain',
		hint: COPY.stateHint.later
	}),
	held: ({ held }) => ({
		word: held ? HELD[held.by](held) : LABELS.blocked,
		tone: 'warn',
		hint: COPY.stateHint.held
	}),
	idle: (record, _now, pass) => {
		// What it has left is not known yet, so it is not said to have nothing.
		if (record.ends?.unknown === 'counting')
			return { word: CALCULATING, tone: 'plain', hint: COPY.stateHint.counting };
		if (record.failed)
			return { word: failedRuns(record.failed.runs), tone: 'warn', hint: COPY.stateHint.held };
		const left = leftOf(record);
		if (left === 0 && !pass && !record.last)
			return { word: NOT_RUN_YET, tone: 'plain', hint: COPY.stateHint.notRunYet };
		return left === 0
			? { word: UP_TO_DATE, tone: 'good', hint: COPY.stateHint.done }
			: { word: COPY.left(left), tone: 'plain', hint: COPY.stateHint.idle };
	},
	off: () => ({ word: TURNED_OFF, tone: 'plain', hint: COPY.stateHint.off }),
	// Why it can't run is a sentence of its own (`problem`); the person must act, so it is Blocked.
	cannot_run: () => ({ word: LABELS.blocked, tone: 'warn', hint: COPY.stateHint.cannotRun })
};

/** `pass`: whether its work is the library's files, counted, or runs. */
export function stateOf(
	record: TaskRecord,
	now: number,
	pass: boolean
): { word: string; tone: Tone; hint: string } {
	return STATES[record.state](record, now, pass);
}

/** A state as the table's one chip: its mark and colour, and a word or two. */
export interface Chip {
	state: BadgeState;
	word: string;
}

/** What a run with a moment of its own waits for, as a chip says it, on a task and on its run. */
export const LATER_CHIP: Record<Schemas['LaterFor'], string> = {
	schedule: COPY.chip.scheduled,
	quiet_hours: COPY.chip.scheduled,
	settling: COPY.chip.settling,
	put_off: COPY.chip.putOff
};

/* What holds a task, as its chip says it; the sentence is in the opened row (`heldSaid`). */
const HELD_CHIP: Record<Schemas['HeldBy'], Chip> = {
	paused: { state: 'paused', word: LABELS.paused },
	quiet_hours: { state: 'queued', word: COPY.chip.scheduled },
	window: { state: 'queued', word: COPY.chip.scheduled },
	benchmark: { state: 'paused', word: LABELS.paused },
	database_check: { state: 'paused', word: LABELS.paused },
	no_room: { state: 'blocked', word: LABELS.blocked },
	password: { state: 'blocked', word: LABELS.blocked },
	other_tasks: { state: 'queued', word: LABELS.queued }
};

/** The chip of a task's row, and whether a press would start it sooner than it will by itself. */
export function chipOfTask(
	record: TaskRecord,
	now: number,
	pass: boolean
): { chip: Chip; starts: boolean } {
	const { state, held, later } = record;
	if (state === 'held' && held) {
		const pausing = held.by === 'paused' && record.running > 0;
		const chip = pausing ? { ...HELD_CHIP.paused, word: COPY.chip.pausing } : HELD_CHIP[held.by];
		return { chip, starts: held.by === 'quiet_hours' || held.by === 'window' };
	}
	if (state === 'later' && later)
		return { chip: { state: 'queued', word: LATER_CHIP[later.why] }, starts: true };
	if (state === 'working')
		return { chip: { state: 'running', word: LABELS.running }, starts: false };
	const { word, tone } = stateOf(record, now, pass);
	const mark: BadgeState = tone === 'good' ? 'done' : tone === 'warn' ? 'blocked' : 'queued';
	return { chip: { state: mark, word }, starts: false };
}

/** What holds a task, as a sentence without its full stop. */
export function heldSaid(held: Held): string {
	return HELD[held.by](held);
}

/** What work with a moment of its own waits for, as a sentence without its full stop. */
export function laterSaid(later: Later, now: number): string {
	return LATER[later.why](later, now);
}

/** An end as a figure standing alone, in lower case: a range, or why there is none; null where
 * nothing counts down to one. */
export function endSaid(ends: Ends | null | undefined, eco = false): string | null {
	if (!ends) return null;
	if (ends.unknown) return NO_END[ends.unknown];
	const said = sayWindow(ends.quick, ends.slow, eco);
	return said === NOT_ENOUGH_TO_SAY ? CALCULATING_FIRST_FILES : said;
}

/** When all of a task's work ends: with the files still coming, where there are any. */
export function wholeEnd(record: TaskRecord): Ends | null {
	return record.with_the_read ?? record.ends ?? null;
}

/** The far end of a range, in seconds, or null with none: which of several ends last. */
export function farEnd(ends: Ends | null): number | null {
	return ends && !ends.unknown ? (ends.slow ?? null) : null;
}

/** How a task's last run went, or that it never ran. */
export function lastSaid(record: TaskRecord, now: number): string {
	return lastRunSaid(record.last ?? null, now);
}

/** The same, of the run itself. */
export function lastRunSaid(
	last: Pick<Schemas['LastRunView'], 'ended_at' | 'seconds' | 'outcome'> | null,
	now: number
): string {
	if (!last) return COPY.never;
	const { ended_at, seconds, outcome } = last;
	const took = seconds === null || seconds === undefined ? null : sayDuration(seconds);
	const said = ENDED[outcome](sayAgo(ended_at, now), took);
	return said.charAt(0).toUpperCase() + said.slice(1);
}
