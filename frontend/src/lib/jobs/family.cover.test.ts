/* What a pass counts where the page gives the work by its kind and attributes none of it to the
 * pass: the sum over the kinds the pass is made of. */
import { describe, expect, it } from 'vitest';
import { passes, type JobsPage } from './family';

type Kind = JobsPage['work'][string];

function kind(over: Partial<Kind>): Kind {
	return {
		...{ done: 0, outstanding: 0, later: 0, failed: 0, waiting: null, left_units: 0, total: null },
		...over
	};
}

/** A page with one pass over these kinds, its own two counts not said. */
function pass(types: string[], work: Record<string, Kind>) {
	const identify = {
		label: 'Identify',
		types,
		on: true,
		ready: true,
		done: 10,
		total: 100,
		runs: [],
		parts: [],
		task: 'identify'
	};
	return passes({ families: { identify }, work } as unknown as JobsPage)[0];
}

describe('a pass whose work the page gives only by kind', () => {
	it('waits for what every one of its kinds waits for, and for no other kind', () => {
		const one = pass(['face_scan', 'watermark_read'], {
			face_scan: kind({ waiting: 30 }),
			watermark_read: kind({ waiting: 5 }),
			thumbnail: kind({ waiting: 400, outstanding: 9 })
		});

		expect(one.now).toBe('35 files left');
		expect(one.moving).toBe(false);
	});

	it('counts what is left in whole files where a kind says no waiting count of its own', () => {
		const one = pass(['face_scan', 'watermark_read'], {
			face_scan: kind({ left_units: 4.2 }),
			watermark_read: kind({ left_units: 2 })
		});

		expect(one.now).toBe('7 files left');
	});

	it('is moving while any one of its kinds has work out', () => {
		const one = pass(['face_scan', 'watermark_read'], {
			face_scan: kind({}),
			watermark_read: kind({ outstanding: 1 })
		});

		expect(one.moving).toBe(true);
	});

	it('is up to date where the page knows nothing of its kinds', () => {
		const one = pass(['face_scan'], {});

		expect(one.now).toBe('Up to date');
		expect(one.moving).toBe(false);
	});
});
