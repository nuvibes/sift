// SPDX-License-Identifier: AGPL-3.0-or-later
/* What canceling a task is said to call off. */
import { expect, it } from 'vitest';
import type { Job } from './family';
import { consequenceFor } from './row-words';

const task = (type: string, by_state: Record<string, number> = {}) =>
	({ type, steps: { by_state } }) as unknown as Job;

it('says a canceled benchmark starts the paused tasks again and keeps the last result', () => {
	expect(consequenceFor(task('performance_benchmark', { queued: 3 }))).toBe(
		"The tasks the benchmark paused start again, and the last benchmark's result stays. You can run the benchmark again afterwards."
	);
});

it('counts only the tasks still to finish', () => {
	const kept = 'Work already done is kept, and you can run the task again afterwards.';
	expect(consequenceFor(task('scan', { queued: 1, done: 8 }))).toBe(
		`This also cancels the 1 task this task started and hasn't finished. ${kept}`
	);
	expect(consequenceFor(task('scan', { queued: 2, running: 1, failed: 4 }))).toBe(
		`This also cancels the 3 tasks this task started and hasn't finished. ${kept}`
	);
	expect(consequenceFor(task('scan', { done: 8 }))).toBe(kept);
});
