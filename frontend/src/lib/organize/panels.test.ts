import { describe, expect, it } from 'vitest';

import { chainHref, pileHref } from './addresses';
import { canOpen, detailFor, itemMovedTo, movedAddress, movedTo, panelFor, wayIn } from './panels';

describe('which component draws a queue', () => {
	it('knows the queues this build ships with', () => {
		expect(panelFor('folders')).toBeDefined();
		expect(canOpen('folders')).toBe(true);
	});

	it('draws every tab of the faces page', () => {
		expect(panelFor('faces')).toBeDefined();
		expect(panelFor('faces-to-name')).toBeDefined();
		expect(panelFor('known-people')).toBeDefined();
	});

	it('draws no tab for the discarded groups, which are a chip of Unnamed faces', () => {
		expect(canOpen('discarded-faces')).toBe(false);
	});

	it('draws no tab for the files whose face and name disagree', () => {
		expect(canOpen('disagreements')).toBe(false);
	});

	it('has no drawing for a queue a newer server might send, and says so rather than throwing', () => {
		expect(panelFor('a-queue-from-next-year')).toBeUndefined();
		expect(canOpen('a-queue-from-next-year')).toBe(false);
	});

	it('draws one item only for the queues with something worth opening', () => {
		expect(detailFor('faces-to-name')).toBeDefined();
		expect(detailFor('discarded-faces')).toBeDefined();
		expect(detailFor('known-people')).toBeDefined();
		expect(detailFor('to-check')).toBeDefined();
		expect(detailFor('unidentified')).toBeDefined();
		expect(detailFor('identified')).toBeDefined();
		expect(detailFor('folders')).toBeUndefined();
	});
});

describe('where a card goes', () => {
	it('opens a queue that has a panel at that panel', () => {
		expect(wayIn({ name: 'folders', opens: null })).toBe('/organize/folders');
	});

	it('opens the filename report at its own page', () => {
		expect(panelFor('filenames')).toBeDefined();
		expect(wayIn({ name: 'filenames', opens: null })).toBe('/organize/filenames');
	});

	it('opens a queue that declares an address THERE, panel or no panel', () => {
		expect(wayIn({ name: 'a-report', opens: '/browse?q=enriched%3Afilename' })).toBe(
			'/browse?q=enriched%3Afilename'
		);
	});

	it('prefers what the server declared over a panel this build happens to have', () => {
		expect(wayIn({ name: 'folders', opens: '/browse' })).toBe('/browse');
	});

	it('goes nowhere for a queue with neither, which is an older client meeting a newer server', () => {
		expect(wayIn({ name: 'a-queue-from-next-year' })).toBeNull();
		expect(wayIn({ name: 'a-queue-from-next-year', opens: null })).toBeNull();
	});
});

describe('the addresses held here rather than assembled by their callers', () => {
	it('names one chain and one group of faces', () => {
		expect(chainHref('k1')).toBe('/organize/duplicates/k1');
		expect(pileHref({ id: 'p1' })).toBe('/organize/faces-to-name/p1');
		expect(pileHref({ id: 'p1', status: 'ignored' })).toBe('/organize/faces-to-name/p1');
	});
});

describe('a queue that has been renamed', () => {
	it('sends each old address to the tab that holds what it held', () => {
		expect(movedTo('unidentified')).toBe('faces-to-name');
		expect(movedTo('handles')).toBe('usernames');
		for (const discarded of ['ignored', 'ignored-faces', 'discarded-faces']) {
			expect(movedTo(discarded)).toBe('faces-to-name');
			expect(movedAddress(discarded, '')).toBe('/organize/faces-to-name?show=discarded');
		}
		expect(movedAddress('unidentified', '?show=small')).toBe('/organize/faces-to-name?show=small');
		expect(movedTo('look-alikes')).toBe('faces');
	});

	it('sends the one list those three briefly became to the page they are tabs of', () => {
		expect(movedTo('to-check')).toBe('faces');
	});

	it('sends the record to the record', () => {
		expect(movedTo('identified')).toBe('known-people');
	});

	it('sends one item of that list to the tab that opens a pile', () => {
		expect(itemMovedTo('to-check')).toBe('faces-to-name');
		expect(itemMovedTo('unidentified')).toBe('faces-to-name');
		expect(itemMovedTo('identified')).toBe('known-people');
		expect(itemMovedTo('folders')).toBeNull();
	});

	it('leaves every other queue exactly where it is', () => {
		expect(movedAddress('folders', '?show=small')).toBeNull();
		expect(movedTo('folders')).toBeNull();
		expect(movedTo('faces')).toBeNull();
		expect(movedTo(undefined)).toBeNull();
	});
});
