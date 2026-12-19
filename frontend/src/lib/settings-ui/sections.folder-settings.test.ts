/* A folder's own import settings have one home, Folders: every older address lands there. */
import { describe, expect, it } from 'vitest';

import { resolveAddress, settingsPath } from './sections';
import { SEARCHABLE } from './ImportingFolders.search';

describe("a folder's own import settings", () => {
	it('land on Folders from the address Tasks and Activity gave them', () => {
		expect(settingsPath(resolveAddress('tasks', 'importing.folders'))).toBe(
			'/settings/library#importing.folders'
		);
		expect(settingsPath(resolveAddress('importing', 'importing.folders'))).toBe(
			'/settings/library#importing.folders'
		);
	});

	it('are found by the search on Folders', () => {
		const entry = SEARCHABLE.find((one) => one.key === 'importing.folders');
		expect(entry?.section).toBe('library');
	});
});
