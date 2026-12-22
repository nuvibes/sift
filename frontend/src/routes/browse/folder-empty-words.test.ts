/* An open folder whose wall comes back empty names the search or filters that emptied it, as the
 * tile wall does, before saying the folder holds nothing to see. */
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';

import { emptyFolderSays } from './question';

describe('an open folder with nothing on its wall', () => {
	it('names the filters or the search that hid its files', () => {
		expect(emptyFolderSays('', true, false)).toBe('No files match these filters.');
		expect(emptyFolderSays('wren', false, false)).toBe('No files match "wren".');
		expect(emptyFolderSays('wren', true, true)).toBe('No files match "wren" with these filters.');
	});

	it('says the folder holds nothing to see only when nothing narrows it', () => {
		expect(emptyFolderSays('', false, false)).toBe(
			'There are no files in this folder that you can see.'
		);
		expect(emptyFolderSays('', false, true)).toBe(
			'This folder has no files of its own. Open a folder above to see its files.'
		);
	});

	it('is what the folder wall is handed, with the press that clears them', () => {
		const page = readFileSync('src/routes/browse/+page.svelte', 'utf8');
		expect(page).toContain(
			'empty={emptyFolderSays(typedWords, filters, insideThisOne.length > 0)}'
		);
		expect(page).toContain('emptyAction={filtered ? clearSearch : undefined}');
	});
});
