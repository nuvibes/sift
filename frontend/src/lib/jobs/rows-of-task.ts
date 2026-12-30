// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a task's card says of its work: its rows on Activity, off the page those rows are drawn
 * from, so a card and a row never say two things. */

import type { components } from '$lib/api/schema';
import type { JobsPage } from './family';
import type { TaskRecord } from './standing';
import { leftOf } from './left';

type Schemas = components['schemas'];
type Task = Pick<Schemas['TaskView'], 'id' | 'title' | 'rows' | 'record'>;

/** One row of Activity a card stands for. */
export interface RowOfTask {
	key: string;
	/** What the row is called there, or the part of it that is this task's. */
	title: string;
	/** Whether it is a pass over the library, whose work is files. */
	pass: boolean;
	record: TaskRecord;
}

/** The parts of a pass that Activity draws on lines of their own: two or more with files, or none. */
export function partsApart(parts: Schemas['PassView']['parts']): Schemas['PassView']['parts'] {
	const counted = parts.filter((one) => one.total > 0);
	return counted.length < 2 ? [] : counted;
}

/* The part of a pass that is one task's: its own files, at the state of the pass they are of. */
function partOf(pass: Schemas['PassView'], key: string, types: readonly string[]): RowOfTask {
	const { record } = pass;
	const parts = pass.parts.filter((one) => types.includes(one.type));
	// By the name it has there: its own line's under the pass, or the pass's where no line is drawn.
	const apart = partsApart(pass.parts).filter((one) => types.includes(one.type));
	const caption = apart.length === 1 ? apart[0].caption : pass.label;
	const title = caption.charAt(0).toUpperCase() + caption.slice(1);
	const on = parts.filter((one) => one.on !== false);
	const row = { key, title, pass: true };
	if (parts.length > 0 && on.length === 0)
		return { ...row, record: { ...record, state: 'off', done: 0, total: 0 } };
	const total = on.reduce((sum, one) => sum + one.total, 0);
	// Not counted yet: the pass says that itself.
	if (total === 0) return { ...row, record };
	const done = on.reduce((sum, one) => sum + Math.min(one.done, one.total), 0);
	const left = total - done;
	const paused = on.every((one) => one.paused);
	return {
		...row,
		record: {
			...record,
			...(paused ? { state: 'held', held: PAUSED } : {}),
			// The rest of the pass is another task's: with nothing of its own left it is at rest.
			...(left === 0 && !paused ? { state: 'idle', failed: null } : {}),
			...(left === 0 || paused ? { ends: null, with_the_read: null } : {}),
			left: left === leftOf(record) ? record.left : { queued: 0, coming: 0, on_request: left },
			done,
			total,
			would_take: null
		}
	};
}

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
					? partOf(pass, key, parts)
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
