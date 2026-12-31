import { expect, it } from 'vitest';

import { COPY } from './Backup.search';

it('names the file a backup goes to the Recycle Bin or is deleted for good', () => {
	expect(COPY.unmarked.binned('sift-1.zip')).toMatch(/^sift-1\.zip goes to the Recycle Bin/);
	expect(COPY.unmarked.forGood('sift-1.zip')).toMatch(
		/^This permanently deletes sift-1\.zip, because the backup folder's drive doesn't have a Recycle Bin/
	);
});

it('names the file a restore replaces everything from, and says it cannot be undone', () => {
	const said = COPY.confirm.consequence('sift-1.zip');

	expect(said).toContain(
		'This replaces your Tags, ratings, People, Collections, settings, faces Sift learned from and uploaded covers with the ones in sift-1.zip.'
	);
	expect(said).toMatch(/It doesn't change your media files\.$/);
});

it('says how far along a copy is, and which copy is ready', () => {
	const { copying, ready } = COPY.switcher.duplicate;

	expect(copying(40)).toBe('Duplicating\u2026 40%');
	expect(ready('harbor')).toBe('harbor is ready. You can open it from the list.');
});
