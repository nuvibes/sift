import { expect, it } from 'vitest';

import { COPY } from './Importing.search';

it('counts the files a scan has still to read, one apart from several', () => {
	expect(COPY.scan.waiting(1, true)).toBe('1 file queued');
	expect(COPY.scan.waiting(1200, true)).toBe('1,200 files queued');
	expect(COPY.scan.waiting(1, false)).toBe('1 file left to read');
	expect(COPY.scan.waiting(1200, false)).toBe('1,200 files left to read');
});
