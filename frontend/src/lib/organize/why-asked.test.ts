import { expect, it } from 'vitest';

import { whyAsked } from './why-asked';

it('says every reason with its count, in the order the server lists them', () => {
	expect(
		whyAsked('Wren Halloway', [
			{ by: 'match', faces: 1200 },
			{ by: 'group', faces: 5 },
			{ by: 'undone', faces: 3 },
			{ by: 'box', faces: 2 }
		])
	).toBe(
		'1,200 look like Wren Halloway, 5 are from a named group, ' +
			'3 had a match undone and 2 are in files a stash-box filed.'
	);
});

it('says nothing where the likeness is the only reason, which the heading already asks', () => {
	expect(whyAsked('Wren', [{ by: 'match', faces: 97 }])).toBe('');
	expect(whyAsked('Wren', [{ by: 'match', faces: 1 }])).toBe('');
});

it('keeps the likeness in the line as soon as there is another reason', () => {
	expect(
		whyAsked('Wren', [
			{ by: 'match', faces: 1 },
			{ by: 'undone', faces: 2 }
		])
	).toBe('1 looks like Wren and 2 had a match undone.');
});

it('says one face in the singular, for each reason', () => {
	const alone = (by: 'match' | 'group' | 'undone' | 'box' | 'unsure') =>
		whyAsked('Wren', [{ by, faces: 1 }]);
	expect(alone('group')).toBe('1 is from a group named Wren.');
	expect(alone('undone')).toBe('1 had a match undone.');
	expect(alone('unsure')).toBe('1 had a name Sift is no longer sure of.');
	expect(alone('box')).toBe('1 is in a file a stash-box filed as Wren.');
});

it('says nothing where no reason came', () => {
	expect(whyAsked('Wren', undefined)).toBe('');
	expect(whyAsked('Wren', [])).toBe('');
});
