import { expect, it } from 'vitest';

import { COPY } from './Logs.search';

it('says how little of the log a narrowed read covered', () => {
	expect(COPY.partly('4 MB')).toBe('Sift only searched the most recent 4 MB of the log.');
	expect(COPY.appNarrowed(COPY.appThere)).toBe(
		'Sift only searched the most recent 500 lines of the Sift app log.'
	);
});

it('names the log whose older lines are left out', () => {
	expect(COPY.olderLeftOut(COPY.library)).toContain(
		'This only shows Library lines from the same period'
	);
});
