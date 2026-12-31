/* Maintenance's figures, grouped the way every count on screen is: never "120000 files" beside a
 * wall saying "8,000 files". */
import { expect, it } from 'vitest';

import { wordsOf } from '$lib/components/common/toast-pieces';
import { COPY } from './Maintenance.search';

it('groups every count it says', () => {
	expect(COPY.files(120000)).toBe('120,000 files');
	expect(COPY.files(1)).toBe('1 file');
	expect(COPY.howMany(2400, 'file', 'files')).toBe('2,400 files');
	expect(COPY.howMany(1, 'file', 'files')).toBe('1 file');
	expect(COPY.toFree(COPY.howMany(2400, 'file', 'files'), '300 MB')).toBe(
		'2,400 files, which frees up 300 MB'
	);
	expect(COPY.rebuild.queued(120000)).toBe('120,000 queued');
	expect(COPY.rebuild.consequence(120000)).toContain(
		'Sift creates new thumbnails for 120,000 files in the background'
	);
	expect(COPY.deleted(2400, 'file', 'files')).toBe('2,400 files were deleted.');
	expect(COPY.deleted(1, 'task', 'tasks')).toBe('1 task was deleted.');
	expect(COPY.deletedFrom(2, 'thumbnail', 'thumbnails')).toBe('thumbnails deleted from');
});

it('names the five largest library folders and opens the rest from their count', () => {
	const held = (n: number) =>
		Array.from({ length: n }, (_, at) => ({
			name: `Folder ${at + 1}`,
			count: 1000 * (n - at),
			folder_id: `f${at + 1}`
		}));
	const said = (n: number) => wordsOf(COPY.tidy.places(held(n)));
	expect(said(2)).toBe('2,000 in Folder 1, 1,000 in Folder 2');
	// One more than five is named too: "1 other folders" says less than its name.
	expect(said(6)).toContain('1,000 in Folder 6');
	expect(said(8)).toMatch(/4,000 in Folder 5, 6,000 in 3 other folders$/);
	expect(wordsOf(COPY.tidy.places(held(8)).at(-1)!.rest!)).toBe(
		', 3,000 in Folder 6, 2,000 in Folder 7, 1,000 in Folder 8'
	);
	expect(COPY.tidy.places(held(2))[1]).toMatchObject({ kind: 'folder', id: 'f1' });
});
