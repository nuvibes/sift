// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a sitting has counted, thrown away whole. */
import { expect, it } from 'vitest';
import { MOST_SEEKS, SeekLog, SpeedTimes } from './inside';

it('forgets the seeks waiting, and has the whole room again', () => {
	const log = new SeekLog();
	for (let at = 0; at < MOST_SEEKS + 5; at += 1) log.note(at, at + 1);
	log.clear();
	expect(log.read()).toEqual([]);
	log.note(1, 2.5);
	expect(log.read()).toEqual([{ from_ms: 1000, to_ms: 2500 }]);
});

it('forgets the time at every speed, and counts afresh', () => {
	const times = new SpeedTimes();
	times.add(1, 400);
	times.add(1.5, 200);
	times.clear();
	expect(times.read()).toEqual({});
	times.add(1.5, 30);
	expect(times.read()).toEqual({ '1.5': 30 });
});
