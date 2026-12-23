/* Where a row of the search list takes you, and what is remembered of it. */
import { describe, expect, it } from 'vitest';

import type { Remembered, Row } from '$lib/search/search.svelte';
import { leaves, pageFor, placeOf } from './search-places';

type Match = Extract<Row, { kind: 'match' }>['match'];

const match = (more: Partial<Match>): Row => ({
	kind: 'match',
	match: { field: null, id: null, value: 'marram & thrift', ...more } as Match
});
const recent = (kind: string, subject: string): Row => ({
	kind: 'recent',
	remembered: { kind, subject, label: 'marram' } as Remembered
});

/** Where pressing the row would go, or null where it would not leave the page. */
function goesTo(row: Row, token: string | null = null): string | null {
	const place = placeOf(row, token);
	return place && pageFor(place);
}

describe('a row that is a thing in the library', () => {
	it.each([
		['people', '/people/x1'],
		['sites', '/sites/x1'],
		['collections', '/collections/x1']
	])('%s: goes to its own page, by its id and never its name', (field, page) => {
		const row = match({ field, id: 'x1' });
		expect(goesTo(row)).toBe(page);
		expect(placeOf(row, null)).toEqual({ kind: field, subject: 'x1', label: 'marram & thrift' });
		expect(leaves(row, null)).toBe(true);
	});

	it.each([
		['tags', '/browse?tags=marram%20%26%20thrift'],
		['in', '/browse?in=marram%20%26%20thrift'],
		['music', '/browse?music=marram%20%26%20thrift']
	])('%s: goes to the library filtered to its name, which survives the address', (field, page) => {
		const row = match({ field, id: 'x1' });
		expect(goesTo(row)).toBe(page);
		expect(new URL(page, 'http://localhost').searchParams.get(field)).toBe('marram & thrift');
	});

	it('is opened where it is a file, which no filter stands for', () => {
		const row = match({ opens: 'file', id: 'f1' });
		expect(goesTo(row)).toBe('/asset/f1');
		expect(placeOf(row, null)?.kind).toBe('file');
	});

	it.each<[string, Partial<Match>]>([
		['a field with no page', { field: 'ext', id: 'x1' }],
		['nothing to say what it is', { id: 'x1' }],
		['a person with no id', { field: 'people' }],
		['a tag with no name', { field: 'tags', id: 'x1', value: '' }]
	])('stays on the page for %s', (_, more) => {
		expect(placeOf(match(more), null)).toBeNull();
		expect(leaves(match(more), null)).toBe(false);
	});

	it('finishes the token instead while one is being typed, even an empty one', () => {
		const row = match({ field: 'people', id: 'x1' });
		expect(goesTo(row, 'people:mar')).toBeNull();
		expect(leaves(row, '')).toBe(false);
	});
});

describe('a row remembered from before', () => {
	it.each([
		['people', '/people/x1'],
		['platforms', '/sites/x1'],
		['sites', '/sites/x1']
	])('%s: still goes where it went, whatever is being typed', (kind, page) => {
		const row = recent(kind, 'x1');
		expect(row.kind === 'recent' && pageFor(row.remembered)).toBe(page);
		expect(leaves(row, 'people:mar')).toBe(true);
	});

	it('goes nowhere where it was only words', () => {
		expect(leaves(recent('text', 'marram'), null)).toBe(false);
	});
});

it('the other rows of the list never leave the page', () => {
	expect(leaves({ kind: 'text', query: 'marram' }, null)).toBe(false);
	expect(leaves({ kind: 'more', group: 'match', reveals: 5 }, null)).toBe(false);
});
