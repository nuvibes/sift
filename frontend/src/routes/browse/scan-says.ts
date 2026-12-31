/* What an empty library says while its first scan waits or runs, in the words its task uses. */

import type { TaskRecord } from '$lib/jobs/standing';

interface ScanSays {
	says: string;
	/** The words before the link to Tasks and Activity. */
	follow: string;
}

const FOLLOW = 'Follow the task in';

type Going = Extract<TaskRecord['state'], 'working' | 'due' | 'later' | 'held'>;

const QUEUED: ScanSays = {
	says: 'The scan is in the queue. Your files appear here when it starts.',
	follow: FOLLOW
};

const SAYS: Record<Going, ScanSays> = {
	working: {
		says: 'Sift is scanning your folders. Your files appear here during the scan.',
		follow: FOLLOW
	},
	due: QUEUED,
	later: QUEUED,
	held: QUEUED
};

/** Null where no scan is waiting or running, so one is offered. */
export function scanSays(record: TaskRecord | null): ScanSays | null {
	if (record === null) return null;
	const { state, held, running, waiting } = record;
	if (state === 'idle' || state === 'off' || state === 'cannot_run') return null;
	if (state !== 'held') return SAYS[state];
	if (running + waiting === 0) return null;
	if (held?.by === 'paused')
		return {
			says: "The scan is in the queue, but it's paused.",
			follow: 'Resume it in'
		};
	if (held?.by === 'quiet_hours')
		return {
			says: 'The scan starts during quiet hours.',
			follow: 'To start it now, open'
		};
	return SAYS.held;
}
