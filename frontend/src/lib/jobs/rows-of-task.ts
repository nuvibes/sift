// SPDX-License-Identifier: AGPL-3.0-or-later

import type { components } from '$lib/api/schema';
import type { JobsPage } from './family';
import type { TaskRecord } from './standing';
import { leftOf } from './left';

type Schemas = components['schemas'];
type Task = Pick<Schemas['TaskView'], 'id' | 'title' | 'rows' | 'record' | 'off'>;

export interface RowOfTask {
	key: string;
	title: string;
	pass: boolean;
	record: TaskRecord;
	of?: string[];
}

export function partsApart(parts: Schemas['PassView']['parts']): Schemas['PassView']['parts'] {
	const counted = parts.filter((one) => one.total > 0);
	return counted.length < 2 ? [] : counted;
}

export function refusedOf(
	record: TaskRecord,
	parts: Schemas['PassView']['parts']
): Record<string, number> {
	const made = new Set(parts.map((one) => one.product));
	return Object.fromEntries(Object.entries(record.refused ?? {}).filter(([key]) => made.has(key)));
}

function partOf(
	task: Task,
	pass: Schemas['PassView'],
	key: string,
	types: readonly string[]
): RowOfTask {
	const parts = pass.parts.filter((one) => types.includes(one.type));
	const record = { ...pass.record, refused: refusedOf(pass.record, parts) };
	const off = task.off !== null && task.off !== undefined;
	const on = off ? parts.filter((one) => one.on !== false) : parts;
	const row = { key, title: pass.label, pass: true };
	if (parts.length > 0 && on.length === 0)
		return { ...row, record: { ...record, state: 'off', done: 0, total: 0 } };
	const pressed = on.length > 0 && on.every((one) => one.on === false);
	const total = on.reduce((sum, one) => sum + one.total, 0);
	if (total === 0) {
		const counting = pass.parts.every((one) => one.total === 0);
		return { ...row, record: counting || parts.length === 0 ? record : { ...record, ...NOTHING } };
	}
	const done = on.reduce((sum, one) => sum + Math.min(one.done, one.total), 0);
	const left = total - done;
	const paused = on.every((one) => one.paused) || record.held?.by === 'paused';
	const rests = (left === 0 || pressed) && !paused;
	return {
		...row,
		record: {
			...record,
			...(paused ? { state: 'held', held: PAUSED } : {}),
			...(rests ? { state: 'idle', failed: null } : {}),
			...(rests || paused ? { ends: null } : {}),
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
	...{ state: 'idle', done: 0, total: 0, running: 0, waiting: 0, parked: 0 },
	...{ held: null, later: null, ends: null, would_take: null, failed: null },
	left: { queued: 0, coming: 0, on_request: 0 }
};

const PAUSED: Schemas['HeldWork'] = { by: 'paused', opens: null, tasks: [], room: null };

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

export function recordOf(task: Task | undefined, page: JobsPage | null): TaskRecord | null {
	return (task && standingOf(task, page)[0]?.record) ?? null;
}
