/* An empty Browse says what the person reading it can do about it. */
import { expect, it } from 'vitest';

import { nothingYet } from '$lib/shell/nothing-yet';

import source from './+page.svelte?raw';

it('tells a guest nothing has been shared with them, and only an admin to add files', () => {
	expect(nothingYet(false)).toBe('Nothing has been shared with you yet.');
	expect(nothingYet(true)).toBe(
		'There are no files here yet. Press Add to choose files or paste a link.'
	);
	expect(source).toMatch(/:\s*nothingYet\(session\.isAdmin\)\}/);
});
