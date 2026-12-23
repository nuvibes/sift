// SPDX-License-Identifier: AGPL-3.0-or-later
/* The address of a row's own picture. */
import { expect, it } from 'vitest';
import { rowStillUrl } from './art';

it('asks the wall the row is on, and changes when the picture does', () => {
	expect(rowStillUrl('/people', { id: 'p1', art: 'first' })).toBe('/api/people/p1/thumb?v=first');
	expect(rowStillUrl('/people', { id: 'p1', art: 'next' })).toBe('/api/people/p1/thumb?v=next');
});

it('keeps an id or a version with marks in it to its own part of the address', () => {
	expect(rowStillUrl('/songs', { id: 'a/b?c', art: 'x&y' })).toBe(
		'/api/songs/a%2Fb%3Fc/thumb?v=x%26y'
	);
});

it('names no version where the server gave none', () => {
	expect(rowStillUrl('/sites', { id: 's1' })).toBe('/api/sites/s1/thumb');
});
