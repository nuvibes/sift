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
		'1,200 look like Wren Halloway, 5 are from a group named Wren Halloway, ' +
			'3 had a match undone and 2 are in files a stash-box filed as Wren Halloway.'
	);
});

it('says one face in the singular, for each reason', () => {
	const alone = (by: 'match' | 'group' | 'undone' | 'box') => whyAsked('Wren', [{ by, faces: 1 }]);
	expect(alone('match')).toBe('1 looks like Wren.');
	expect(alone('group')).toBe('1 is from a group named Wren.');
	expect(alone('undone')).toBe('1 had a match undone.');
	expect(alone('box')).toBe('1 is in a file a stash-box filed as Wren.');
});

it('says nothing where no reason came', () => {
	expect(whyAsked('Wren', undefined)).toBe('');
	expect(whyAsked('Wren', [])).toBe('');
});
