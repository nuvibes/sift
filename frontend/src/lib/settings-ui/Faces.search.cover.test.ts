import { expect, it } from 'vitest';

import { COPY } from './Faces.search';

it('names the row that is waiting for the models, and the press that brings them', () => {
	const said = COPY.models.notReady('Accuracy');

	expect(said).toMatch(/^\u201cAccuracy\u201d appears after you download the models/);
	expect(said).toContain(`with \u201c${COPY.models.download}\u201d`);
});

it('counts the people an update of a subscription brought, one or many', () => {
	const { said } = COPY.subscriptions;

	expect(said(null, 0, '')).toBe('Not checked yet');
	expect(said('updated', 1, 'today')).toBe(
		'Imported a newer file with 1 new person, checked today'
	);
	expect(said('updated', 1200, 'today')).toContain('1,200 new people');
	expect(said('unchanged', 0, 'today')).toBe('Up to date, checked today');
});

it('says a failed check kept what the last file held, and nothing where it held nobody', () => {
	const { checking, kept } = COPY.subscriptions;

	expect(kept(1)).toBe("Sift kept the 1 Person from this subscription's last file.");
	expect(kept(12)).toContain("Sift kept the 12 People from this subscription's last file");
	expect(kept(0)).toBe('');
	expect(checking('harbor')).toBe('Checking harbor.');
});
