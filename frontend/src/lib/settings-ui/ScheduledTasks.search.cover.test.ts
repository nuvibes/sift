import { expect, it } from 'vitest';

import { COPY } from './ScheduledTasks.search';

it('says when a run failed or was canceled, each apart from one that finished', () => {
	expect(COPY.when.lastDryFailed('today')).toBe('Dry run failed today');
	expect(COPY.when.lastCanceled('today')).toBe('Last run canceled today');
	expect(COPY.when.lastFailed('today')).toBe('Last run failed today');
	expect(COPY.when.lastRan('today', null)).toBe('Last finished today');
	expect(COPY.when.lastRan('today', '4 min')).toBe('Last finished today, 4 min');
});

it('puts the exact time before what the run said', () => {
	expect(COPY.when.said('March 4, 2:00 AM', 'Nothing to do')).toBe(
		'March 4, 2:00 AM. Nothing to do'
	);
});
