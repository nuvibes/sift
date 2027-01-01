import { describe, expect, it } from 'vitest';

import { startsWithAVerb } from '../../../../scripts/lib/vocabulary.js';
import * as labels from './pick-labels';
import { PARTLY_APPLIED, tagConfirmLabel } from './pick-labels';

describe('the words on the finishing button', () => {
	it('names no number when nothing is ticked', () => {
		expect(tagConfirmLabel(0)).toBe('Add Tags');
	});

	it('is singular for one', () => {
		expect(tagConfirmLabel(1)).toBe('Add this Tag');
	});

	it('counts the rest', () => {
		expect(tagConfirmLabel(4)).toBe('Add these 4 Tags');
	});

	it('never says zero of anything', () => {
		expect(tagConfirmLabel(0)).not.toContain('0');
	});
});

describe('the words when a tick has been CLEARED', () => {
	it('says the taking-off on its own', () => {
		expect(tagConfirmLabel(0, 1)).toBe('Remove tag');
		expect(tagConfirmLabel(0, 3)).toBe('Remove these 3 Tags');
	});

	it('says both halves when there are both', () => {
		expect(tagConfirmLabel(2, 1)).toBe('Add 2, remove 1');
	});

	it('leaves the adding-only sentence exactly where it was', () => {
		expect(tagConfirmLabel(4)).toBe(tagConfirmLabel(4, 0));
	});

	it('never says zero of anything, with either number', () => {
		for (const label of [tagConfirmLabel]) {
			expect(label(0, 0)).not.toContain('0');
			expect(label(0, 2)).not.toContain('0');
			expect(label(2, 0)).not.toContain('0');
		}
	});

	it('names one act with one verb: Add to join, Remove to leave, on every sheet', () => {
		for (const label of [tagConfirmLabel]) {
			for (const [on, off] of [
				[0, 0],
				[1, 0],
				[3, 0],
				[0, 1],
				[0, 3],
				[2, 1]
			]) {
				const said = label(on, off);
				expect(startsWithAVerb(said), said).toBe(true);
				expect(said.split(' ')[0], said).toBe(on === 0 && off > 0 ? 'Remove' : 'Add');
				if (on > 0 && off > 0) expect(said, said).toMatch(/, remove\b/);
			}
		}
	});
});

describe('the sheet words that are kept', () => {
	it('are the tag sheet only: the other places finish on the pick in their Add to lists', () => {
		expect(Object.keys(labels).sort()).toEqual(['PARTLY_APPLIED', 'tagConfirmLabel']);
	});
});

describe('what a half tick says', () => {
	it('says what is already true of part of the selection, not what the mark looks like', () => {
		expect(PARTLY_APPLIED).toBe('Some of the selected files already have this');
	});
});
