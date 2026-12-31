/* An empty library with a scan on its way says so, and never offers another. */
import { describe, expect, it } from 'vitest';
import type { TaskRecord } from '$lib/jobs/standing';
import { held, later, record } from '$lib/jobs/testing-records';
import { scanSays } from './scan-says';

const says = (one: TaskRecord) => scanSays(one)?.says;

describe('what an empty library says of its scan', () => {
	it('is nothing while no scan waits or runs, or none is known of', () => {
		expect(scanSays(null)).toBeNull();
		for (const one of [record(), record({ state: 'off' }), record({ state: 'cannot_run' })])
			expect(says(one)).toBeUndefined();
		expect(says(held('paused')), 'paused with nothing of it waiting').toBeUndefined();
	});

	it('is where the scan stands', () => {
		expect(says(record({ state: 'due', waiting: 1 }))).toContain(
			'Your files appear here when it starts'
		);
		expect(says(later('put_off'))).toContain('Your files appear here when it starts');
		expect(says(record({ state: 'working', running: 1, waiting: 4 }))).toContain('is scanning');
		expect(says({ ...held('quiet_hours'), waiting: 2 })).toContain('quiet hours');
		expect(says({ ...held('paused'), waiting: 1 })).toContain('paused');
		expect(says({ ...held('no_room'), waiting: 1 })).toContain(
			'Your files appear here when it starts'
		);
	});
});
