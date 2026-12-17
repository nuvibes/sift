import { describe, expect, it } from 'vitest';
import { addedToFilter } from './add-to-filter';
import { taken } from './query-parts';
import { quoted, valuesIn } from './quoting';

/* The query string of an address the function answered. */
function paramsOf(address: string): URLSearchParams {
	expect(address.startsWith('/browse')).toBe(true);
	return new URLSearchParams(address.slice('/browse'.length));
}

const AWKWARD = ['say "hi"', '"quoted"', 'a:b', 'two words', 'x, "y" | z', 'ends with "', '-lead'];

describe('adding picked things to the Files filter', () => {
	it('says any of them with a pipe, and all of them with a comma', () => {
		expect(paramsOf(addedToFilter('', 'people', ['Ana', 'Bo'], false)).get('people')).toBe(
			'Ana|Bo'
		);
		expect(paramsOf(addedToFilter('', 'people', ['Ana', 'Bo'], true)).get('people')).toBe('Ana,Bo');
		expect(paramsOf(addedToFilter('', 'tags', ['solo'], false)).get('tags')).toBe('solo');
	});

	it('keeps every filter already there and drops only where the wall stood', () => {
		const address = addedToFilter(
			'?q=beach&media=video&from=01ABC&near=40&offset=60&sort=added',
			'tags',
			['sun'],
			false
		);
		const params = paramsOf(address);
		expect(params.get('q')).toBe('beach');
		expect(params.get('media')).toBe('video');
		expect(params.get('sort')).toBe('added');
		expect(params.get('tags')).toBe('sun');
		expect(params.has('from') || params.has('near') || params.has('offset')).toBe(false);
	});

	it('joins one held value or a list of demands, never twice the same', () => {
		expect(paramsOf(addedToFilter('?tags=sun', 'tags', ['sea'], false)).getAll('tags')).toEqual([
			'sun,sea'
		]);
		expect(
			paramsOf(addedToFilter('?tags=sun,sea', 'tags', ['sea', 'sky'], true)).getAll('tags')
		).toEqual(['sun,sea,sky']);
		expect(paramsOf(addedToFilter('?tags=sun', 'tags', ['sun'], false)).get('tags')).toBe('sun');
	});

	it('types the clause beside a held choice or refusal, which one value cannot say', () => {
		const either = paramsOf(addedToFilter('?q=beach&tags=sun|sea', 'tags', ['sky', 'rain'], false));
		expect(either.get('tags')).toBe('sun|sea');
		expect(either.get('q')).toBe('beach tags:sky|rain');
		const refused = paramsOf(addedToFilter('?people=-Ana', 'people', ['Bo'], false));
		expect(refused.get('people')).toBe('-Ana');
		expect(refused.get('q')).toBe('people:Bo');
		const choice = paramsOf(addedToFilter('?sites=One', 'sites', ['Two', 'Three'], false));
		expect(choice.get('sites')).toBe('One');
		expect(choice.get('q')).toBe('sites:Two|Three');
	});

	it.each(AWKWARD)('carries %s through a parameter and back unchanged', (name) => {
		const alone = paramsOf(addedToFilter('', 'collections', [name, 'other'], false));
		expect(taken(alone.get('collections') ?? '').values).toEqual([name, 'other']);
		const both = paramsOf(addedToFilter('', 'collections', [name, 'other'], true));
		expect(taken(both.get('collections') ?? '')).toEqual({
			excluded: false,
			all: true,
			values: [name, 'other']
		});
	});

	it.each(AWKWARD)('carries %s through a typed clause and back unchanged', (name) => {
		const typed = paramsOf(addedToFilter('?tags=a|b', 'tags', [name, 'other'], false)).get('q');
		expect(typed).toBe(`tags:${quoted(name)}|other`);
		expect(valuesIn((typed ?? '').slice('tags:'.length)).values).toEqual([name, 'other']);
	});
});
