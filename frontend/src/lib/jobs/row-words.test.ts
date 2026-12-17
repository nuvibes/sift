/* The second line of a row on Activity. */
import { describe, expect, it } from 'vitest';
import type { Job } from './family';
import { doingOf } from './row-words';

function scan(state: string, note: string | null = null): Job {
	return { name: 'Scanning folder', subject: 'Holiday', state, note } as unknown as Job;
}

describe('what a row says it is doing', () => {
	it('says what it is doing while it runs', () => {
		expect(doingOf(scan('running', '40 files'), null)).toBe('Scanning folder \u00b7 40 files');
	});

	it('no longer says it once Done, keeping its note', () => {
		expect(doingOf(scan('done', 'Found 3 new files.'), null)).toBe('Found 3 new files.');
		expect(doingOf(scan('done'), null)).toBeNull();
	});
});
