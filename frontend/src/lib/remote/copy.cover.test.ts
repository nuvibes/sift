// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the Remote calls each length in its two lists. */
import { expect, it } from 'vitest';

import { clipWords, TIMER_SECONDS, timerWords } from './copy';

it('says each length of the timer in the unit it is read in, and none as no timer', () => {
	expect(TIMER_SECONDS.map(timerWords)).toEqual([
		'No timer',
		'After 10 seconds',
		'After 30 seconds',
		'After 1 minute',
		'After 5 minutes'
	]);
});

it('says a clip by the seconds it keeps', () => {
	expect(clipWords(30)).toBe('Last 30 seconds');
});
