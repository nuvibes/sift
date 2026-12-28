// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from 'vitest';
import { filesNamed, pieceOf, thing, undoneOf, wordsOf } from './toast-pieces';

const files = (count: number) =>
	Array.from({ length: count }, (_, n) => ({ id: `f${n}`, name: `f${n}.mp4` }));

describe('files named in a toast', () => {
	it('names one or two in full, and the first of more', () => {
		expect(wordsOf(filesNamed(files(1)))).toBe('f0.mp4');
		expect(wordsOf(filesNamed(files(2)))).toBe('f0.mp4 and f1.mp4');
		expect(wordsOf(filesNamed(files(3)))).toBe('f0.mp4 and 2 more');
	});

	it('opens onto a first few of a long list and counts the rest', () => {
		const rest = filesNamed(files(30)).at(-1)?.rest ?? [];
		expect(rest.filter((one) => one.kind === 'asset')).toHaveLength(20);
		expect(wordsOf(rest)).toMatch(/, f20\.mp4 and 9 more$/);
	});

	it('counts the files past the ones it was handed', () => {
		const named = filesNamed(files(20), 50);
		expect(wordsOf(named)).toBe('f0.mp4 and 49 more');
		expect(wordsOf(named.at(-1)?.rest ?? [])).toMatch(/, f19\.mp4 and 30 more$/);
		expect(wordsOf(filesNamed(files(1), 2))).toBe('f0.mp4 and 1 more');
	});

	it('links no file it has no name for', () => {
		expect(filesNamed([{ id: 'x', name: '' }])).toEqual([{ text: 'A file' }]);
		expect(wordsOf(filesNamed([...files(1), { id: 'x', name: '' }]))).toBe('f0.mp4 and a file');
	});
});

describe('an act just undone', () => {
	it('is said as its own line, its things named and not linked', () => {
		const line = ['You named 5 faces as ', thing('person', 'p1', 'Wren Hale')].map(pieceOf);
		const said = undoneOf({ pieces: line, what: 'not read' });

		expect(wordsOf(said)).toBe('Undone: You named 5 faces as Wren Hale');
		expect(said.some((one) => one.kind)).toBe(false);
	});

	it('keeps the rest of a long list a press away', () => {
		const said = undoneOf({ pieces: filesNamed(files(5)).map(pieceOf) });

		expect(wordsOf(said)).toBe('Undone: f0.mp4 and 4 more');
		expect(wordsOf(said.at(-1)?.rest ?? [])).toBe(', f1.mp4, f2.mp4, f3.mp4 and f4.mp4');
	});

	it('is said in plain words where the line has no pieces, and shortly where it has none', () => {
		expect(wordsOf(undoneOf({ what: 'Moved to clips' }))).toBe('Undone: Moved to clips');
		expect(wordsOf(undoneOf({}))).toBe('Undone');
	});
});
