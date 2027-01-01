import { beforeEach, describe, expect, it, vi } from 'vitest';
import { asNamedFilters, partsOf, sameFilters, taken, typedParts, written } from './query-parts';
import { savedQuery, type ParsedClause, type ParsedQuery } from '$lib/search/search.svelte';

const answer = vi.hoisted(() => ({
	parsed: { text: '', clauses: [], terms: {}, problems: [], filters: 0 } as ParsedQuery
}));

vi.mock('$lib/search/search.svelte', async (original) => {
	const real = await original<typeof import('$lib/search/search.svelte')>();
	return { ...real, parseQuery: vi.fn(async () => answer.parsed) };
});

function clause(over: Partial<ParsedClause> & { query: string }): ParsedClause {
	return { field: null, values: [], negated: false, present: null, match: 'all', ...over };
}

describe('taking one apart', () => {
	it('reads a single value', () => {
		expect(taken('Alice')).toEqual({ excluded: false, all: false, values: ['Alice'] });
	});

	it('takes the minus off rather than leaving it stuck to the first value', () => {
		expect(taken('-Alice')).toEqual({ excluded: true, all: false, values: ['Alice'] });
	});

	it('splits any-of on the pipe', () => {
		expect(taken('Alice|Bea')).toEqual({ excluded: false, all: false, values: ['Alice', 'Bea'] });
	});

	it('splits all-of on the comma, and remembers WHICH it was', () => {
		expect(taken('Alice,Bea')).toEqual({ excluded: false, all: true, values: ['Alice', 'Bea'] });
	});

	it('reads an excluded list', () => {
		expect(taken('-Alice|Bea')).toEqual({ excluded: true, all: false, values: ['Alice', 'Bea'] });
	});

	it('is not all-of on a single value, whichever separator was never there', () => {
		expect(taken('Alice').all).toBe(false);
	});

	it('is all-of on a single value that kept its comma', () => {
		expect(taken('Alice,')).toEqual({ excluded: false, all: true, values: ['Alice'] });
		expect(taken('Alice|').all).toBe(false);
		expect(taken('"Alice,"').all).toBe(false);
	});

	it('drops empty pieces rather than keeping a value with no name', () => {
		expect(taken('Alice||').values).toEqual(['Alice']);
		expect(taken('').values).toEqual([]);
	});
});

describe('writing one back', () => {
	it('is the inverse of reading it, for every shape', () => {
		for (const value of [
			'Alice',
			'Alice,',
			'-Alice',
			'Alice|Bea',
			'Alice,Bea',
			'-Alice|Bea',
			'-Alice,Bea'
		]) {
			expect(written(taken(value)), value).toBe(value);
		}
	});

	it('spells the separator from what the pair carries rather than from the caller', () => {
		expect(written({ excluded: false, all: true, values: ['a', 'b'] })).toBe('a,b');
		expect(written({ excluded: true, all: false, values: ['a', 'b'] })).toBe('-a|b');
	});
});

describe('reading a whole saved query', () => {
	it('names every dimension it holds, in the order it was written', () => {
		const parts = partsOf('tags=PMV&sites=Pmvhaven');

		expect(parts.map((one) => one.field)).toEqual(['tags', 'sites']);
		expect(parts[0].values).toEqual(['PMV']);
	});

	it('leaves the CURSOR out, which is a position rather than something anybody chose', () => {
		const parts = partsOf('from=01J5T6R7S8MNP6QRSTVWXYZ7A8&tags=PMV');

		expect(parts.map((one) => one.field)).toEqual(['tags']);
	});

	it('leaves the typed query out, because it has no dimension and no values to tick', () => {
		expect(partsOf('q=tags%3Abeach&tags=PMV').map((one) => one.field)).toEqual(['tags']);
	});

	it('leaves out anything the query language does not name', () => {
		expect(partsOf('utm_source=somewhere&tags=PMV').map((one) => one.field)).toEqual(['tags']);
	});

	it('carries the exclusion through, so a chip can be struck rather than lit', () => {
		const parts = partsOf('people=-Somebody');

		expect(parts[0].excluded).toBe(true);
		expect(parts[0].values).toEqual(['Somebody']);
	});

	it("reads a wall's OWN vocabulary when it is handed one", () => {
		const parts = partsOf('hair_color=BLONDE&sort=largest', ['hair_color', 'gender']);

		expect(parts.map((one) => one.field)).toEqual(['hair_color']);
		expect(parts[0].values).toEqual(['BLONDE']);
	});

	it('finds nothing in an empty query rather than one nameless part', () => {
		expect(partsOf('')).toEqual([]);
	});
});

describe('moving what is typed into named filters', () => {
	beforeEach(() => {
		answer.parsed = { text: '', clauses: [], terms: {}, problems: [], filters: 0 };
	});

	it('leaves a query with no typed half exactly as it was', async () => {
		expect(await asNamedFilters('tags=beach&fav=yes')).toBe('tags=beach&fav=yes');
	});

	it('writes a typed filter as the parameter that means the same thing', async () => {
		answer.parsed = {
			text: '',
			terms: {},
			problems: [],
			filters: 0,
			clauses: [
				clause({ query: 'people:"Neve Arbogast"', field: 'people', values: ['Neve Arbogast'] })
			]
		};

		const moved = new URLSearchParams(await asNamedFilters('q=people%3A%22Neve+Arbogast%22'));
		expect(moved.get('people')).toBe('Neve Arbogast');
		expect(moved.get('q')).toBeNull();
	});

	it('carries the exclusion and the joiner through, so the filter still means what it meant', async () => {
		answer.parsed = {
			text: '',
			terms: {},
			problems: [],
			filters: 0,
			clauses: [
				clause({
					query: 'tags:runway OR tags:Edited',
					field: 'tags',
					values: ['runway', 'Edited'],
					match: 'any'
				}),
				clause({ query: '-people:Somebody', field: 'people', values: ['Somebody'], negated: true })
			]
		};

		const moved = new URLSearchParams(await asNamedFilters('q=whatever'));
		expect(moved.get('tags')).toBe('runway|Edited');
		expect(moved.get('people')).toBe('-Somebody');
	});

	it('keeps the free WORDS in the box, because words are what the box is for', async () => {
		answer.parsed = {
			text: 'beach party',
			terms: {},
			problems: [],
			filters: 0,
			clauses: [clause({ query: 'tags:runway', field: 'tags', values: ['runway'] })]
		};

		const moved = new URLSearchParams(await asNamedFilters('q=tags%3Arunway+beach+party'));
		expect(moved.get('tags')).toBe('runway');
		expect(moved.get('q')).toBe('beach party');
	});

	it('keeps a field named twice in the words, since the address holds one value to a name', async () => {
		answer.parsed = {
			text: '',
			terms: {},
			problems: [],
			filters: 0,
			clauses: [
				clause({ query: 'tags:runway', field: 'tags', values: ['runway'] }),
				clause({ query: '-tags:Edited', field: 'tags', values: ['Edited'], negated: true }),
				clause({ query: 'people:Somebody', field: 'people', values: ['Somebody'] })
			]
		};
		const moved = new URLSearchParams(await asNamedFilters('q=whatever&people=Held'));
		expect(moved.getAll('tags')).toEqual(['runway']);
		expect(moved.getAll('people')).toEqual(['Held']);
		expect(moved.get('q')).toBe('-tags:Edited people:Somebody');
	});

	it('leaves a clause it cannot spell where the server wrote it', async () => {
		answer.parsed = {
			text: '',
			terms: {},
			problems: [],
			filters: 0,
			clauses: [
				clause({ query: 'tags:a OR people:b', field: null, values: ['a', 'b'], match: 'any' }),
				clause({ query: 'loops:any', field: 'loops', present: true }),
				clause({ query: 'tags:"a,b"', field: 'tags', values: ['a,b'] }),
				clause({ query: 'fav:yes', field: 'fav', values: ['yes'] })
			]
		};

		const moved = new URLSearchParams(await asNamedFilters('q=anything'));
		expect(moved.get('fav')).toBe('yes');
		expect(moved.get('q')).toBe('tags:a OR people:b loops:any tags:"a,b"');
	});

	it('adds to a dimension the address already names rather than replacing it', async () => {
		answer.parsed = {
			text: '',
			terms: {},
			problems: [],
			filters: 0,
			clauses: [clause({ query: 'tags:runway', field: 'tags', values: ['runway'] })]
		};

		const moved = new URLSearchParams(await asNamedFilters('tags=beach&q=tags%3Arunway'));
		expect(moved.getAll('tags')).toEqual(['beach']);
		expect(moved.get('q')).toBe('tags:runway');
	});

	it('changes nothing when the parser could not answer', async () => {
		answer.parsed = { text: 'tags:runway', clauses: [], terms: {}, problems: [], filters: 0 };

		expect(await asNamedFilters('q=tags%3Arunway')).toBe('q=tags%3Arunway');
	});
});

describe('recognising the screen as a filter somebody kept', () => {
	const held = (query: string) => partsOf(query);

	it('is true when the same filters are written in a different order', () => {
		expect(sameFilters(held('tags=runway&people=Anna'), held('people=Anna&tags=runway'))).toBe(
			true
		);
	});

	it('ignores the cursor and the typed words, because neither is a filter', () => {
		expect(
			sameFilters(held('from=01J5T6R7S8MNP6QRSTVWXYZ7A8&tags=runway'), held('tags=runway'))
		).toBe(true);
	});

	it('is false when one holds a filter the other does not', () => {
		expect(sameFilters(held('tags=runway'), held('tags=runway&fav=yes'))).toBe(false);
	});

	it('is false when a value differs, however slightly', () => {
		expect(sameFilters(held('tags=runway'), held('tags=Runway'))).toBe(false);
	});

	it('tells an exclusion from an inclusion', () => {
		expect(sameFilters(held('people=Anna'), held('people=-Anna'))).toBe(false);
	});

	it('tells any-of from all-of', () => {
		expect(sameFilters(held('tags=a|b'), held('tags=a,b'))).toBe(false);
	});

	it('does not call two values written the other way round the same filter', () => {
		expect(sameFilters(held('tags=a|b'), held('tags=b|a'))).toBe(false);
	});

	it('finds nothing in common between two empty queries rather than calling them equal by accident', () => {
		expect(sameFilters(held(''), held(''))).toBe(true);
	});
});

describe('a query somebody typed', () => {
	const fields = ['people', 'sites', 'in', 'media', 'tags'];

	it('reads a token per filter, and quotes that hold a space', () => {
		const parts = typedParts('sites:Discord in:"Sift Downloads" media:video', fields);

		expect(parts).toEqual([
			{ field: 'sites', values: ['Discord'], all: false, excluded: false },
			{ field: 'in', values: ['Sift Downloads'], all: false, excluded: false },
			{ field: 'media', values: ['video'], all: false, excluded: false }
		]);
	});

	it('carries an exclusion, and gathers one field written twice', () => {
		const parts = typedParts('-tags:beach people:jane people:kim', fields);

		expect(parts[0]).toEqual({ field: 'tags', values: ['beach'], all: false, excluded: true });
		expect(parts[1].values).toEqual(['jane', 'kim']);
	});

	it('leaves out free words and fields this version does not know', () => {
		expect(typedParts('sunset cliff:high people:jane', fields)).toEqual([
			{ field: 'people', values: ['jane'], all: false, excluded: false }
		]);
	});
});

describe('a name that begins with a minus', () => {
	const kinds = ['in', 'tags', 'sites', 'people'];

	it.each(kinds)('%s: a quoted name stays included, through every spelling', (field) => {
		const named = { excluded: false, all: false, values: ['-Raw Cuts'] };

		expect(written(named)).toBe('"-Raw Cuts"');
		expect(taken(written(named))).toEqual(named);
		expect(typedParts(`${field}:"-Raw Cuts"`, kinds)).toEqual([{ field, ...named }]);
		const typed = savedQuery(`${field}=${encodeURIComponent(written(named))}`);
		expect(typed).toBe(`${field}:"-Raw Cuts"`);
		expect(typedParts(typed, kinds)).toEqual([{ field, ...named }]);
	});

	it.each(kinds)('%s: a refused name keeps its own minus', (field) => {
		const refused = { excluded: true, all: false, values: ['-Raw Cuts', 'b'] };

		expect(written(refused)).toBe('-"-Raw Cuts"|b');
		expect(taken(written(refused))).toEqual(refused);
		const typed = savedQuery(`${field}=${encodeURIComponent(written(refused))}`);
		expect(typed).toBe(`-${field}:"-Raw Cuts"|b`);
		expect(typedParts(typed, kinds)).toEqual([{ field, ...refused }]);
	});

	it('reads a bare minus as a refusal on either side of the colon', () => {
		const refused = { field: 'in', excluded: true, all: false, values: ['Raw'] };

		expect(typedParts('in:-Raw', kinds)).toEqual([refused]);
		expect(typedParts('-in:Raw', kinds)).toEqual([refused]);
		expect(savedQuery('in=-Raw+Cuts')).toBe('-in:"Raw Cuts"');
	});

	it('keeps a quoted separator inside its value', () => {
		expect(taken('"a,b"|c')).toEqual({ excluded: false, all: false, values: ['a,b', 'c'] });
		expect(written({ excluded: false, all: true, values: ['a|b', 'c'] })).toBe('"a|b",c');
	});
});
