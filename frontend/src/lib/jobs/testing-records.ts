// SPDX-License-Identifier: AGPL-3.0-or-later
/* A task's record for a test, from the few facts the test is about: idle and up to date unless
 * something is said. */
import type { components } from '$lib/api/schema';
import type { TaskRecord } from './standing';

type Schemas = components['schemas'];

const NOTHING: TaskRecord = {
	state: 'idle',
	held: null,
	later: null,
	problem: null,
	lacks: null,
	on: [],
	running: 0,
	waiting: 0,
	parked: 0,
	left: { queued: 0, coming: 0, on_request: 0 },
	done: 0,
	total: 0,
	refused: {},
	ends: null,
	would_take: null,
	last: null,
	failed: null
};

export function record(
	over: Partial<Omit<TaskRecord, 'left'>> & { left?: Partial<TaskRecord['left']> } = {}
): TaskRecord {
	return { ...NOTHING, ...over, left: { ...NOTHING.left, ...over.left } };
}

export function range(quick: number, slow: number): Schemas['Ends'] {
	return { quick, slow, unknown: null };
}

export function noEnd(unknown: Schemas['NoEnd']): Schemas['Ends'] {
	return { quick: null, slow: null, unknown };
}

export function held(by: Schemas['HeldBy'], over: Partial<Schemas['HeldWork']> = {}): TaskRecord {
	return record({ state: 'held', held: { by, opens: null, tasks: [], room: null, ...over } });
}

export function later(why: Schemas['LaterFor'], over: Partial<Schemas['Later']> = {}): TaskRecord {
	return record({ state: 'later', later: { at: 0, why, said: '', folders: [], ...over } });
}

/** A pass on the page, by its record. */
export function passOf(
	label: string,
	standing: TaskRecord,
	over: Partial<Schemas['PassView']> = {}
): Schemas['PassView'] {
	return {
		label,
		record: standing,
		types: [],
		parts: [],
		task: null,
		pace: null,
		runs: [],
		...over
	};
}

/** A chore on the page, by its record. */
export function choreOf(
	job_type: string,
	label: string,
	standing: TaskRecord,
	task: string | null = null
): Schemas['Chore'] {
	return { job_type, label, record: standing, task };
}

/** What every page draws of the queue, idle but for these facts. */
export function glanceOf(facts: Partial<Schemas['QueueGlance']> = {}): Schemas['QueueGlance'] {
	return {
		importing: { files: 0, asset_id: null, name: null },
		arriving: 0,
		scanning: 0,
		followed: {},
		running: 0,
		working: 0,
		password_wanted: 0,
		checking_database: false,
		stepping_back: false,
		turbo_mode: false,
		step_back_share: 25,
		step_back_for: null,
		step_back_over: [],
		...facts
	};
}

/** The page of the queue as every drawer of tasks reads it, with these passes and chores. */
export function pageOf(
	families: Record<string, Schemas['PassView']> = {},
	housekeeping: Schemas['Chore'][] = []
): Schemas['JobsPage'] {
	return {
		jobs: [],
		families,
		housekeeping,
		importing: { files: 0, asset_id: null, name: null }
	} as unknown as Schemas['JobsPage'];
}
