// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a batch rename sends, and the word beside a row that does not get the template's name. */
import { beforeEach, expect, it, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ api: { get: vi.fn(), post } }));

import { applyRename, previewRename, rowNote, type RenameRow } from './batch-rename';

beforeEach(() => {
	post.mockReset().mockResolvedValue({ answered: true });
});

it('previews and renames the same files the same way, each at its own address', async () => {
	const body = {
		asset_ids: ['a', 'b'],
		template: '{name} {n}',
		on_clash: 'skip',
		location_id: 'copy-1'
	};
	expect(await previewRename(['a', 'b'], '{name} {n}', 'skip', 'copy-1')).toEqual({
		answered: true
	});
	expect(await applyRename(['a', 'b'], '{name} {n}', 'skip', 'copy-1')).toEqual({
		answered: true
	});
	expect(post.mock.calls).toEqual([
		['/organize/rename/preview', { body }],
		['/organize/rename', { body }]
	]);
});

it('says why a row keeps its name, or that another file takes it', () => {
	const note = (state: RenameRow['state']) =>
		rowNote({ asset_id: 'a', before: 'a.mp4', after: 'b.mp4', reason: null, state });
	expect(note('taken')).toBe('Name taken');
	expect(note('twice')).toBe('Another file already has this name');
	expect(note('same')).toBe('Keeps its name');
	expect(note('refused')).toBe("Can't be renamed");
});
