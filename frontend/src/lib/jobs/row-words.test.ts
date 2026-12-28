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

	it('says on a canceled row how far the task got, and no other note', () => {
		const ended = { ...scan('canceled', 'Trips quiet.'), names } as Job;
		expect(doingOf(ended, null)).toBe('Scanning folder \u00b7 Trips quiet.');
		expect(
			doingPieces(ended, null)
				.map((one) => one.text)
				.join('')
		).toBe('Scanning folder \u00b7 Trips quiet.');
		// Written while it ran: true of that moment, and of nothing now.
		const cut = scan('canceled', 'Reading file 4 of 9');
		expect(doingOf(cut, null)).toBe('Scanning folder');
		expect(doingPieces({ ...cut, names: { ...names, note: [] } } as Job, null)).toEqual([]);
	});

	it('says nothing of it on a row that failed, whose reason stands in its place', () => {
		expect(doingPieces({ ...scan('failed'), names } as Job, null)).toEqual([]);
	});
});
