import { expect, it } from 'vitest';

import { COPY } from './Importing.search';

it('counts the files a scan has still to read, one apart from several', () => {
	expect(COPY.scan.waiting(1)).toBe('1 file queued');
	expect(COPY.scan.waiting(1200)).toBe('1,200 files queued');
});
