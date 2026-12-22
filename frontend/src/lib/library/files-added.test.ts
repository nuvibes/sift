// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from 'vitest';

import { thing } from '$lib/components/common/toast-pieces';
import { picturesSaid } from '$lib/entity/entity-counts';
import { overChunks } from './bulk';
import { addedFiles, staysPut } from './files-added';

const done = (changed: number, only: { id: string; name: string } | null = null) => ({
	changed,
	skipped: 0,
	reason: null,
	reason_many: null,
	vault_locked: false,
	only
});
const clip = { id: 'a1', name: 'a.mp4' };

describe('what a press that added files says', () => {
	it('names the one file, linked, and counts several in the noun of the wall', () => {
		expect(addedFiles(done(1, clip))).toEqual(thing('asset', 'a1', 'a.mp4'));
		expect(addedFiles(done(3))).toEqual({ text: '3 files' });
		expect(addedFiles(done(3), picturesSaid)).toEqual({ text: '3 pictures' });
	});

	it('counts one the server named nothing for', () => {
		expect(addedFiles(done(1))).toEqual({ text: '1 file' });
	});

	it('says one file stays, or every file', () => {
		expect(staysPut(done(1))).toBe('. The file stays in its folder.');
		expect(staysPut(done(2))).toBe('. Every file stays in its folder.');
	});
});

describe('the one file of a write sent in several requests', () => {
	const ids = Array.from({ length: 1500 }, (_, at) => `a${at}`);
	const answering = (answers: ReturnType<typeof done>[]) =>
		overChunks(ids, async () => answers.shift() ?? done(0));

	it('is kept where the others added none', async () => {
		expect((await answering([done(0), done(1, clip), done(0)])).only).toEqual(clip);
	});

	it('is dropped where another request added one too', async () => {
		expect((await answering([done(1, clip), done(0), done(1, clip)])).only).toBeNull();
	});
});
