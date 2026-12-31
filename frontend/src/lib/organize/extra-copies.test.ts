import { expect, it } from 'vitest';
import { askConsequence } from './extra-copies.svelte';

const count = (copies: number, files: number) => ({
	copies,
	files,
	size_bytes: 347_451,
	after: null
});

it('says a confirm with nothing to remove now in two sentences', () => {
	expect(askConsequence('disk', count(0, 0))).toBe(
		"This doesn't delete anything now, but Sift will delete any extra copies it finds later from your disk. Deleted copies don't go to the Recycle Bin, so you can't restore them."
	);
	expect(askConsequence('sift', count(0, 0))).toBe(
		"This doesn't remove anything now, but Sift will remove any extra copies it finds later. The copies stay on your disk, and you can undo this in History."
	);
});

it('agrees its verb with one copy', () => {
	expect(askConsequence('disk', count(1, 1))).toContain(
		'1 copy of 1 file is deleted from your disk now, which frees up 347 kB'
	);
	expect(askConsequence('disk', count(1, 1))).toContain(
		'Sift also deletes extra copies it finds later.'
	);
	expect(askConsequence('sift', count(1, 1))).toContain(
		'1 copy of 1 file is removed from Sift now'
	);
});
