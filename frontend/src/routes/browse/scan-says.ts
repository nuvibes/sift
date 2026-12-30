/* What an empty library says while its first scan waits or runs, in the words its task uses. */

import type { TaskRecord } from '$lib/jobs/standing';
import type { TaskView } from '$lib/jobs/tasks.svelte';

interface ScanSays {
	says: string;
	/** The words before the link to Tasks and Activity. */
	follow: string;
}

const FOLLOW = 'Follow the task in';

type Going = Extract<TaskRecord['state'], 'working' | 'due' | 'later' | 'held'>;

const QUEUED: ScanSays = {
	says: 'The scan of your folders is queued. Your files appear here once it starts.',
	follow: FOLLOW
};

const SAYS: Record<Going, ScanSays> = {
	working: {
		says: 'Sift is scanning your folders. Your files appear here as it reads them.',
		follow: FOLLOW
	},
	due: QUEUED,
	later: QUEUED,
	held: QUEUED
};

/** Null where no scan is waiting or running, so one is offered. */
export function scanSays(task: Pick<TaskView, 'record'> | undefined): ScanSays | null {
	if (task === undefined) return null;
	const { state, held, running, waiting } = task.record;
	if (state === 'idle' || state === 'off' || state === 'cannot_run') return null;
	if (state !== 'held') return SAYS[state];
	if (running + waiting === 0) return null;
	if (held?.by === 'paused')
		return {
			says: 'The scan of your folders is queued, but the task is paused.',
			follow: 'To start it, resume the task in'
		};
	if (held?.by === 'quiet_hours')
		return {
			says: 'The scan of your folders waits for quiet hours.',
			follow: 'To run it now, open the task in'
		};
	return SAYS.held;
}
