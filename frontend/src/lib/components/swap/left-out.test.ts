// SPDX-License-Identifier: AGPL-3.0-or-later
/* What keeps a file out of a swap, by name: one reason, two, more, and one with no name here. */
import { describe, expect, it } from 'vitest';

import { pieceOf, wordsOf, type ToastPiece } from '$lib/components/common/toast-pieces';
import { leftOutPieces, namedFile } from './left-out';
import type { KeptOutFile } from './wire';

const ada = { kind: 'person', id: 'p1', name: 'Ada Byron', mark: 'local' } as const;
const vale = { kind: 'site', id: 's1', name: 'Cedar Vale', mark: 'swap' } as const;
const trips = { kind: 'folder', id: 'f1', name: 'Trips', mark: 'swap' } as const;

const said = (mark: KeptOutFile['mark'], ...by: KeptOutFile['by']) =>
	wordsOf(leftOutPieces('a.mp4', { mark, by })).replace(
		"a.mp4 isn't offered, because the file ",
		''
	);

describe('what keeps a file out of a swap', () => {
	it('says one reason, and links the thing that carries the mark', () => {
		expect(said('local')).toBe('is kept local');
		expect(said(null, ada)).toBe('is filed under Ada Byron, who is kept local');
		expect(said(null, trips)).toBe('is in the folder Trips, which is kept out of swaps');
		const runs = leftOutPieces('a.mp4', { by: [vale] }) as ToastPiece[];
		expect(runs.find((run) => run.kind === 'site')).toMatchObject({ id: 's1', text: 'Cedar Vale' });
	});

	it('says two, and opens the others past two', () => {
		expect(said('swap', ada)).toBe(
			'is kept out of swaps and is filed under Ada Byron, who is kept local'
		);
		expect(said(null, ada, vale)).toBe(
			'is filed under Ada Byron, who is kept local, and is filed under the Site Cedar Vale, which is kept out of swaps'
		);
		expect(said(null, ada, vale, trips)).toBe(
			'is filed under Ada Byron, who is kept local, and for 2 more reasons'
		);
		const fold = leftOutPieces('a.mp4', { by: [ada, vale, trips] })
			.map(pieceOf)
			.at(-1)!;
		expect(wordsOf(fold.rest)).toBe(
			', is filed under the Site Cedar Vale, which is kept out of swaps, and is in the folder Trips, which is kept out of swaps'
		);
	});

	it('says a thing by its kind where its name is not shown, and a file the same way', () => {
		expect(said(null, { ...ada, id: null, name: null })).toBe(
			'is filed under a person, who is kept local'
		);
		expect(namedFile({ id: null, name: null, mark: null, by: [] })).toBe('A file');
		expect(wordsOf(leftOutPieces('a.mp4', { by: [] }))).toBe("a.mp4 isn't offered in a swap");
	});
});
