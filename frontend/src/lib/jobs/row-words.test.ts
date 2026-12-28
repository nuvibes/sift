/* The second line of a row on Activity. */
import { describe, expect, it } from 'vitest';
import type { Job } from './family';
import { doingOf, doingPieces } from './row-words';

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

describe('a note that names a folder', () => {
	const piece = (text: string, id: string | null = null) => ({
		...{ text, id, kind: id ? 'folder' : null, href: null, gone: false, rest: [], lead: '' }
	});
	const names = {
		title: [],
		reason: [],
		which: [],
		note: [piece('Trips', 'd1'), piece(' quiet.')]
	};

	it('is read as the plain line is, with the folder still a thing to link', () => {
		const job = { ...scan('running', '1 folder quiet.'), names } as Job;
		const pieces = doingPieces(job, '4 steps');
		expect(pieces.map((one) => one.text).join('')).toBe(
			'Scanning folder \u00b7 Trips quiet. \u00b7 4 steps'
		);
		expect(pieces.filter((one) => one.kind).map((one) => one.id)).toEqual(['d1']);
	});

	it('says on a canceled row what the task had done, whether or not it names a thing', () => {
		const ended = { ...scan('canceled', 'Trips quiet.'), names } as Job;
		expect(doingOf(ended, null)).toBe('Scanning folder \u00b7 Trips quiet.');
		expect(
			doingPieces(ended, null)
				.map((one) => one.text)
				.join('')
		).toBe('Scanning folder \u00b7 Trips quiet.');
		expect(doingOf(scan('canceled', 'Counted 4 of 9 files.'), null)).toBe(
			'Scanning folder \u00b7 Counted 4 of 9 files.'
		);
		expect(doingOf(scan('canceled'), null)).toBe('Scanning folder');
	});

	it('says nothing of it on a row that failed, whose reason stands in its place', () => {
		expect(doingPieces({ ...scan('failed'), names } as Job, null)).toEqual([]);
	});
});
