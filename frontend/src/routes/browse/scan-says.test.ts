/* An empty library with a scan on its way says so, and never offers another. */
import { describe, expect, it } from 'vitest';
import { scanSays } from './scan-says';

const task = { running: false, waiting: 0, held: 0, paused: false };

describe('what an empty library says of its scan', () => {
	it('is nothing while no scan waits or runs, or none is known of', () => {
		expect([scanSays(undefined), scanSays(task)]).toEqual([null, null]);
	});

	it('is where the scan stands', () => {
		const says = (one: Partial<typeof task>) => scanSays({ ...task, ...one })?.says;
		expect(says({ waiting: 1 })).toContain('is queued. Your files');
		expect(says({ running: true, waiting: 4, held: 4 })).toContain('is scanning');
		expect(says({ waiting: 2, held: 2 })).toContain('quiet hours');
		expect(says({ waiting: 1, paused: true })).toContain('paused');
	});
});
