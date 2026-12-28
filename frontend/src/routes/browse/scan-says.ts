/* What an empty library says while its first scan waits or runs, in the words its task uses. */

import type { TaskView } from '$lib/jobs/tasks.svelte';

interface ScanSays {
	says: string;
	/** The words before the link to Tasks and Activity. */
	follow: string;
}

const FOLLOW = 'Follow the task in';

/** Null where no scan is waiting or running, so one is offered. */
export function scanSays(
	task: Pick<TaskView, 'running' | 'waiting' | 'held' | 'paused'> | undefined
): ScanSays | null {
	if (task === undefined || (!task.running && task.waiting === 0)) return null;
	if (task.paused)
		return {
			says: 'The scan of your folders is queued, but the task is paused.',
			follow: 'To start it, resume the task in'
		};
	if (task.running)
		return {
			says: 'Sift is scanning your folders. Your files appear here as it reads them.',
			follow: FOLLOW
		};
	if (task.held >= task.waiting)
		return {
			says: 'The scan of your folders is queued: it runs during quiet hours.',
			follow: 'To run it now, open the task in'
		};
	return {
		says: 'The scan of your folders is queued. Your files appear here once it starts.',
		follow: FOLLOW
	};
}
