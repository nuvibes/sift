// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from 'vitest';
import { filesNamed, wordsOf } from './toast-pieces';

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
