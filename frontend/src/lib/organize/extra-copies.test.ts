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
		"No extra copy is deleted now, but each one found later is deleted from your disk. Deleted copies don't go to the Trash, and you can't restore them."
	);
	expect(askConsequence('sift', count(0, 0))).toBe(
		'No extra copy leaves Sift now, but each one found later does. The copies stay on your disk, and Undo in History brings them back to Sift.'
	);
});

it('agrees its verb with one copy', () => {
	expect(askConsequence('disk', count(1, 1))).toContain(
		'1 copy of 1 file is deleted from your disk now, freeing'
	);
	expect(askConsequence('disk', count(1, 1))).toContain(', and so is each extra copy found later.');
	expect(askConsequence('sift', count(1, 1))).toContain('1 copy of 1 file leaves Sift now,');
});
