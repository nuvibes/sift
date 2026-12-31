// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a task's card says of its work: its rows on Activity, off the page those rows are drawn
 * from, so a card and a row never say two things. */

import type { components } from '$lib/api/schema';
import type { JobsPage } from './family';
import type { TaskRecord } from './standing';
import { leftOf } from './left';

type Schemas = components['schemas'];
type Task = Pick<Schemas['TaskView'], 'id' | 'title' | 'rows' | 'record' | 'off'>;

/** One row of Activity a card stands for. */
export interface RowOfTask {
	key: string;
	/** What the row is called there. */
	title: string;
	/** Whether it is a pass over the library, whose work is files. */
	pass: boolean;
	record: TaskRecord;
	/** The parts of the task whose files these are, by name, where a task is several rows. */
	of?: string[];
}

/** The parts of a pass that Activity draws on lines of their own: two or more with files, or none. */
export function partsApart(parts: Schemas['PassView']['parts']): Schemas['PassView']['parts'] {
	const counted = parts.filter((one) => one.total > 0);
	return counted.length < 2 ? [] : counted;
}

/** What a pass could not make for some files, of these parts of it alone. */
export function refusedOf(
	record: TaskRecord,
	parts: Schemas['PassView']['parts']
): Record<string, number> {
	const made = new Set(parts.map((one) => one.product));
	return Object.fromEntries(Object.entries(record.refused ?? {}).filter(([key]) => made.has(key)));
}

/* The part of a pass that is one task's: its own files, at the state of the pass they are of. */
function partOf(
	task: Task,
	pass: Schemas['PassView'],
	key: string,
	types: readonly string[]
): RowOfTask {
	const parts = pass.parts.filter((one) => types.includes(one.type));
	const record = { ...pass.record, refused: refusedOf(pass.record, parts) };
	/* A part that starts only on a press is left out of the pass, and is still this task's, with files
	   left: only a switch turns it off. */
	const off = task.off !== null && task.off !== undefined;
	const on = off ? parts.filter((one) => one.on !== false) : parts;
	const row = { key, title: pass.label, pass: true };
	if (parts.length > 0 && on.length === 0)
		return { ...row, record: { ...record, state: 'off', done: 0, total: 0 } };
	const pressed = on.length > 0 && on.every((one) => one.on === false);
	const total = on.reduce((sum, one) => sum + one.total, 0);
	/* Not counted yet: the pass says that itself. Counted at nothing, no file wants this part, and
	   what the pass is doing is another task's. */
	if (total === 0) {
		const counting = pass.parts.every((one) => one.total === 0);
		return { ...row, record: counting || parts.length === 0 ? record : { ...record, ...NOTHING } };
	}
	const done = on.reduce((sum, one) => sum + Math.min(one.done, one.total), 0);
	const left = total - done;
	/* Paused as a part, or with the whole pass, whatever its own files came to. */
	const paused = on.every((one) => one.paused) || record.held?.by === 'paused';
	const rests = (left === 0 || pressed) && !paused;
	return {
		...row,
		record: {
			...record,
			...(paused ? { state: 'held', held: PAUSED } : {}),
			// The rest of the pass is another task's: with nothing of its own left it is at rest.
			...(rests ? { state: 'idle', failed: null } : {}),
			...(rests || paused ? { ends: null, with_the_read: null } : {}),
			left:
				left === leftOf(record) && !pressed
					? record.left
					: { queued: 0, coming: 0, on_request: left },
			done,
			total,
			would_take: null
		}
	};
}

const NOTHING: Partial<TaskRecord> = {
	...{ state: 'idle', done: 0, total: 0, running: 0, waiting: 0, held: null, later: null },
	...{ ends: null, with_the_read: null, would_take: null, failed: null },
	left: { queued: 0, coming: 0, on_request: 0 }
};

const PAUSED: Schemas['HeldWork'] = { by: 'paused', opens: null, tasks: [], room: null };

/** The rows a task is, in the order Activity draws them, or itself where it has none there; none
 * before the page is read. */
export function standingOf(task: Task, page: JobsPage | null): RowOfTask[] {
	if (task.record) return [{ key: task.id, title: task.title, pass: false, record: task.record }];
	return task.rows.flatMap(({ key, parts }): RowOfTask[] => {
		const pass = page?.families?.[key];
		if (pass)
			return [
				parts.length > 0
					? partOf(task, pass, key, parts)
					: { key, title: pass.label, pass: true, record: pass.record }
			];
		const chore = page?.housekeeping?.find((one) => one.job_type === key);
		return chore ? [{ key, title: chore.label, pass: false, record: chore.record }] : [];
	});
}

/** How a task of one row stands, or null before that is known. */
export function recordOf(task: Task | undefined, page: JobsPage | null): TaskRecord | null {
	return (task && standingOf(task, page)[0]?.record) ?? null;
}
