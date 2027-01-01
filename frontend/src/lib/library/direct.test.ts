import { describe, expect, it } from 'vitest';
import { directContents } from './direct';

describe('directContents', () => {
	it('asks for the folder and not what is under it', () => {
		expect(directContents({ in: 'parent' })).toEqual({ in: 'parent', depth: 'direct' });
	});

	it('needs nothing but the folder itself', () => {
		expect(Object.keys(directContents({ in: 'parent' })).sort()).toEqual(['depth', 'in']);
	});

	it("never writes into `q`, where somebody's own words live", () => {
		expect(directContents({ in: 'parent' }).q).toBeUndefined();
	});

	it('leaves a SEARCH alone: looking for something in a folder looks under it', () => {
		const asked = { in: 'parent', q: 'sunset' };
		expect(directContents(asked)).toEqual(asked);
	});

	it('treats a blank query as no query', () => {
		expect(directContents({ in: 'parent', q: '  ' })).toEqual({
			in: 'parent',
			q: '  ',
			depth: 'direct'
		});
	});

	it('does not write into what it was given', () => {
		const asked = { in: 'parent' };
		directContents(asked);
		expect(asked).toEqual({ in: 'parent' });
	});
});
