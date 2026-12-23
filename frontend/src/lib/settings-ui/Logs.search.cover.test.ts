import { expect, it } from 'vitest';

import { COPY } from './Logs.search';

it('says how little of the log a narrowed read covered', () => {
	expect(COPY.partly('4 MB')).toBe(
		'Only the newest 4 MB of the log was searched. Older lines were not.'
	);
	expect(COPY.appNarrowed(COPY.appThere)).toBe(
		'The filter searched only the newest 500 lines of the Sift app log.'
	);
});

it('names the log whose older lines are left out', () => {
	expect(COPY.olderLeftOut(COPY.library)).toContain(' Library lines are left out');
});
