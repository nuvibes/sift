import { expect, it } from 'vitest';

import { COPY } from './ScheduledTasks.search';

it('says when a run failed or was canceled, each apart from one that finished', () => {
	expect(COPY.when.lastDryFailed('today')).toBe('Dry run failed today');
	expect(COPY.when.last.partly('today')).toBe('Last finished today, with some work left');
	expect(COPY.when.last.nothing_to_do('today')).toBe('Last ran today, with nothing to do');
	expect(COPY.when.last.no_longer_applies('today')).toBe('Last run no longer needed today');
	expect(COPY.when.last.canceled('today')).toBe('Last run canceled today');
	expect(COPY.when.last.failed('today')).toBe('Last run failed today');
	expect(COPY.when.last.done('today', null)).toBe('Last finished today');
	expect(COPY.when.last.done('today', '4 min')).toBe('Last finished today, 4 min');
});

it('puts the exact time before what the run said', () => {
	expect(COPY.when.said('March 4, 2:00 AM', 'Nothing to do')).toBe(
		'March 4, 2:00 AM. Nothing to do'
	);
});
