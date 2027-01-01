import { describe, expect, it } from 'vitest';
import {
	applyFilter,
	applySuggestion,
	chipLabel,
	chipPrefixLength,
	chipsFromParsed,
	chipText,
	dropToken,
	addressQuery,
	readAddress,
	rowFor,
	ruleText,
	sameChip,
	quoted,
	savedQuery,
	SearchBox,
	singleFor,
	serialise,
	storedQuery,
	type ParsedClause,
	type Remembered,
	type Suggestions
} from './search.svelte';

function ran(query: string): Remembered {
	return { kind: 'query', subject: query, label: query };
}

function offered(partial: Partial<Suggestions>): Suggestions {
	return {
		token: null,
		filters: [],
		matches: [],
		recent: [],
		replace_from: null,
		matched_from: null,
		for_query: '',
		...partial
	};
}

type Suggested = Suggestions['matches'][number];
function suggested(row: Partial<Suggested> & Pick<Suggested, 'value'>): Suggested {
	return {
		detail: null,
		count: null,
		opens: null,
		field: null,
		id: null,
		art: null,
		cover_asset_id: null,
		cover_upload_id: null,
		cover_at_ms: null,
		cover_frame: null,
		icon: null,
		...row
	};
}

function clause(over: Partial<ParsedClause> & { query: string }): ParsedClause {
	return { field: null, values: [], negated: false, present: null, match: 'all', ...over };
}

describe('splicing in the value that was picked', () => {
	it('replaces from where the server said the token starts', () => {
		expect(applySuggestion('people:ja', 'Jane Doe', 'people', 0)).toBe('people:"Jane Doe" ');
		expect(applySuggestion('tags:beach people:ja', 'Jane Doe', 'people', 11)).toBe(
			'tags:beach people:"Jane Doe" '
		);
	});

	it('keeps a value with a colon in it intact', () => {
		expect(applySuggestion('in:c:/photos', 'c:/photos/holiday', 'in', 0)).toBe(
			'in:c:/photos/holiday '
		);
	});

	it('does not quote a value that does not need it', () => {
		expect(applySuggestion('tags:be', 'beach', 'tags', 0)).toBe('tags:beach ');
	});

	it('quotes a value containing a comma, because the modal splits on one', () => {
		expect(applySuggestion('tags:be', 'beach, party', 'tags', 0)).toBe('tags:"beach, party" ');
	});

	it('doubles a quote inside the quoted value, so it neither ends the value nor is lost', () => {
		expect(applySuggestion('tags:x', 'a "b" c', 'tags', 0)).toBe('tags:"a ""b"" c" ');
	});

	it('refuses an offset that is outside the text rather than clamping it', () => {
		expect(applySuggestion('tags:', 'beach', 'tags', 999)).toBe('tags:');
		expect(applySuggestion('tags:', 'beach', 'tags', -1)).toBe('tags:');
	});
});

describe('refusing a completion aimed at text that has changed', () => {
	it('knows whether the rows on screen describe what is in the box', () => {
		const box = new SearchBox();
		box.suggestions = offered({ token: 'tags', replace_from: 0, for_query: 'tags:be' });

		expect(box.describes('tags:be')).toBe(true);
		expect(box.describes('tags:be cat')).toBe(false);
	});
});

describe('the words themselves, offered as a row', () => {
	function box(over: Partial<Suggestions>): SearchBox {
		const made = new SearchBox();
		made.suggestions = offered(over);
		return made;
	}

	const person = suggested({ value: 'Hollowgrain', count: 3, field: 'people', id: 'p1' });

	it('is first, so the row a hand lands on is what the box already did', () => {
		const rows = box({ for_query: 'hollowgrain', matches: [person] }).rows;

		expect(rows[0]).toEqual({ kind: 'text', query: 'hollowgrain' });
		expect(rows[1]?.kind).toBe('match');
	});

	it('is not offered inside a token, where every row completes the filter', () => {
		const rows = box({ token: 'people', for_query: 'people:hollo', matches: [person] }).rows;

		expect(rows.every((row) => row.kind !== 'text')).toBe(true);
	});

	it('is not offered with nothing typed, or with nothing to be confused with', () => {
		expect(box({ for_query: '', matches: [person] }).rows.some((r) => r.kind === 'text')).toBe(
			false
		);
		expect(box({ for_query: 'hollowgrain', matches: [] }).rows.some((r) => r.kind === 'text')).toBe(
			false
		);
	});

	it('carries the id of the thing it offers, so picking it needs no second lookup', () => {
		const rows = box({ for_query: 'hollowgrain', matches: [person] }).rows;
		const match = rows.find((row) => row.kind === 'match');

		expect(match?.kind === 'match' && match.match.id).toBe('p1');
	});
});

describe('walking the dropdown with the arrow keys', () => {
	function box(rows: string[]): SearchBox {
		const made = new SearchBox();
		made.suggestions = offered({
			token: 'tags',
			matches: rows.map((value) => suggested({ value, field: 'tags' }))
		});
		return made;
	}

	it('starts at the top going down and at the bottom going up', () => {
		const down = box(['a', 'b', 'c']);
		down.move(1);
		expect(down.highlighted).toBe(0);

		const up = box(['a', 'b', 'c']);
		up.move(-1);
		expect(up.highlighted).toBe(2);
	});

	it('wraps back to nothing selected rather than to the far end', () => {
		const walking = box(['a', 'b']);
		walking.move(1);
		walking.move(1);
		walking.move(1);
		expect(walking.highlighted).toBe(-1);
	});

	it('does nothing when there is nothing to walk', () => {
		const empty = box([]);
		empty.move(1);
		expect(empty.highlighted).toBe(-1);
	});

	it('offers what the box remembers when no token is being typed', () => {
		const recent = new SearchBox();
		recent.suggestions = offered({ recent: [ran('beach'), ran('sunset')] });
		expect(recent.rows).toEqual([
			{ kind: 'recent', remembered: ran('beach') },
			{ kind: 'recent', remembered: ran('sunset') }
		]);
	});

	it('offers matches when one is', () => {
		expect(
			box(['beach']).rows.map((row) => (row.kind === 'match' ? row.match.value : null))
		).toEqual(['beach']);
	});

	it('offers matches from a bare word even with no single token', () => {
		const bare = new SearchBox();
		bare.suggestions = offered({
			token: null,
			replace_from: 0,
			matches: [
				suggested({ value: 'Hollis Danforth', count: 3, field: 'people' }),
				suggested({ value: 'holiday', count: 9, field: 'tags' })
			]
		});
		expect(bare.rows.map((row) => (row.kind === 'match' ? row.match.value : null))).toEqual([
			'Hollis Danforth',
			'holiday'
		]);
	});

	it('forgets what was highlighted when it is dismissed', () => {
		const open = box(['a']);
		open.open = true;
		open.move(1);
		open.dismiss();
		expect(open.open).toBe(false);
		expect(open.highlighted).toBe(-1);
	});
});

describe('putting a chosen filter in the box', () => {
	it('leaves the caret inside the token, with no trailing space', () => {
		expect(applyFilter('', 'tags', 0)).toBe('tags:');
		expect(applyFilter('peop', 'people', 0)).toBe('people:');
	});

	it('replaces the half-typed word rather than appending to it', () => {
		expect(applyFilter('tags:beach dur', 'duration', 11)).toBe('tags:beach duration:');
	});

	it('appends when there is no word being typed', () => {
		expect(applyFilter('tags:beach ', 'people', 11)).toBe('tags:beach people:');
	});

	it('refuses an offset that is outside the text rather than clamping it', () => {
		expect(applyFilter('tags:', 'tags', 999)).toBe('tags:');
		expect(applyFilter('tags:', 'tags', -1)).toBe('tags:');
	});
});

describe('taking the half-typed word off, once it has become a chip', () => {
	it('removes the word the chip was made out of', () => {
		expect(dropToken('peo', 0)).toBe('');
		expect(dropToken('tags:beach dur', 11)).toBe('tags:beach ');
	});

	it('leaves a line with nothing being typed alone', () => {
		expect(dropToken('tags:beach ', 11)).toBe('tags:beach ');
	});

	it('refuses an offset outside the text rather than clamping it', () => {
		expect(dropToken('people', 999)).toBe('people');
		expect(dropToken('people', -1)).toBe('people');
	});
});

describe('the order the dropdown offers things in', () => {
	const FILTER = {
		field: 'tags',
		label: 'Tags',
		hint: 'Anything you have tagged',
		example: 'tags:beach',
		set_from: null
	};

	it('puts the library first, then the filters, then what was searched before', () => {
		const box = new SearchBox();
		box.suggestions = offered({
			filters: [FILTER],
			matches: [suggested({ value: 'beach', count: 4, field: 'tags' })],
			recent: [ran('sunset')]
		});

		expect(box.rows.map((row) => row.kind)).toEqual(['match', 'filter', 'recent']);
	});

	it('offers the filters on their own for an empty box', () => {
		const box = new SearchBox();
		box.suggestions = offered({ filters: [FILTER] });

		expect(box.rows).toEqual([{ kind: 'filter', filter: FILTER }]);
	});

	it('walks all three groups as one list', () => {
		const box = new SearchBox();
		box.suggestions = offered({
			filters: [FILTER],
			matches: [suggested({ value: 'beach', count: 4, field: 'tags' })],
			recent: [ran('sunset')]
		});

		box.move(1);
		expect(box.highlighted).toBe(0);
		box.move(1);
		box.move(1);
		expect(box.rows[box.highlighted].kind).toBe('recent');
	});
});

describe('a query held as chips and text', () => {
	const BEACH = { field: 'tags', value: 'beach' };
	const PARTY = { field: 'tags', value: 'beach party' };

	it('writes a chip the way the query language does', () => {
		expect(chipText(BEACH)).toBe('tags:beach');
		expect(chipText(PARTY)).toBe('tags:"beach party"');
	});

	it('puts the chips first and the typing after', () => {
		expect(serialise([BEACH], 'sun')).toBe('tags:beach sun');
		expect(serialise([BEACH, PARTY], '')).toBe('tags:beach tags:"beach party" ');
		expect(serialise([], 'sun')).toBe('sun');
		expect(serialise([], '')).toBe('');
	});

	it('measures the chips so an offset into the whole query can be moved into the text', () => {
		const chips = [BEACH];
		const query = serialise(chips, 'sun');

		expect(query.slice(chipPrefixLength(chips))).toBe('sun');
	});

	it('measures nothing when there are no chips', () => {
		expect(chipPrefixLength([])).toBe(0);
	});

	it('measures a trailing chip including the space after it', () => {
		const chips = [BEACH];
		expect(serialise(chips, '').length).toBe(chipPrefixLength(chips));
	});

	it('knows when two chips mean the same filter', () => {
		expect(sameChip(BEACH, { field: 'tags', value: 'beach' })).toBe(true);
		expect(sameChip(BEACH, { field: 'people', value: 'beach' })).toBe(false);
		expect(sameChip(BEACH, PARTY)).toBe(false);
	});

	it('takes chips and leftover text from what the parser made of a query', () => {
		const split = chipsFromParsed({
			text: 'sunset',
			clauses: [
				clause({ query: 'tags:beach', field: 'tags', values: ['beach'] }),
				clause({ query: 'tags:party', field: 'tags', values: ['party'] }),
				clause({ query: 'people:"Jane Doe"', field: 'people', values: ['Jane Doe'] })
			],
			terms: {},
			problems: [],
			filters: 0
		});

		expect(split.text).toBe('sunset');
		expect(split.chips.map((chip) => chipText(chip))).toEqual([
			'tags:beach',
			'tags:party',
			'people:"Jane Doe"'
		]);
		expect(split.chips.every((chip) => chip.simple)).toBe(true);
	});

	it('round-trips a value that needed quoting', () => {
		const { chips } = chipsFromParsed({
			text: '',
			clauses: [clause({ query: 'tags:"beach party"', field: 'tags', values: ['beach party'] })],
			terms: {},
			problems: [],
			filters: 0
		});
		expect(serialise(chips, '')).toBe('tags:"beach party" ');
	});

	it('keeps a compound clause whole rather than splitting it into chips that all have to hold', () => {
		const { chips } = chipsFromParsed({
			text: '',
			clauses: [
				clause({ query: 'tags:a OR tags:b', field: 'tags', values: ['a', 'b'], match: 'any' })
			],
			terms: {},
			problems: [],
			filters: 0
		});

		expect(chips).toHaveLength(1);
		expect(chipText(chips[0])).toBe('tags:a OR tags:b');
		expect(chips[0].value).toBe('a or b');
		expect(chips[0].simple).toBe(false);
	});

	it('labels an exclusion and a presence question as what they ask', () => {
		expect(
			chipLabel(clause({ query: '-tags:beach', field: 'tags', values: ['beach'], negated: true }))
		).toBe('not beach');
		expect(
			chipLabel(
				clause({ query: '-tags', field: 'tags', values: [], negated: true, present: false })
			)
		).toBe('none');
		expect(chipLabel(clause({ query: 'tags:any', field: 'tags', values: [], present: true }))).toBe(
			'any'
		);
	});
});

describe('saved searches', () => {
	it('reads a search saved as named parameters', () => {
		expect(savedQuery('tags=beach&type=video')).toBe('tags:beach type:video');
	});

	it('reads a search saved as a whole query', () => {
		expect(savedQuery(storedQuery('tags:a OR tags:b -people'))).toBe('tags:a OR tags:b -people');
	});

	it('quotes a stored value that would otherwise come apart', () => {
		expect(savedQuery('people=Jane+Doe')).toBe('people:"Jane Doe"');
	});

	it('keeps every value of a parameter given more than once', () => {
		expect(savedQuery('tags=beach&tags=sunset')).toBe('tags:beach tags:sunset');
	});

	it('reads a search that mixes the two spellings', () => {
		expect(savedQuery('q=tags%3Aa+OR+tags%3Ab&rating=4%2B')).toBe('tags:a OR tags:b rating:4+');
	});

	it('is nothing for a search that filters on nothing', () => {
		expect(savedQuery('')).toBe('');
	});

	it('puts a refusal on the token and quotes each value of a list on its own', () => {
		expect(savedQuery('in=-Raw+Cuts')).toBe('-in:"Raw Cuts"');
		expect(savedQuery('people=Jane+Doe|Kim')).toBe('people:"Jane Doe"|Kim');
		expect(savedQuery('tags=a,b')).toBe('tags:a,b');
		expect(savedQuery('in="-Raw"')).toBe('in:"-Raw"');
	});

	it('quotes a value that begins with a minus or holds a pipe', () => {
		expect(quoted('-Raw')).toBe('"-Raw"');
		expect(quoted('a|b')).toBe('"a|b"');
		expect(quoted('a-b')).toBe('a-b');
	});

	it("reads the Same music strip's filter, which names a file by its ID", () => {
		expect(savedQuery('same_music=01HX0000000000000000000001')).toBe(
			'same_music:01HX0000000000000000000001'
		);
	});
});

describe('writing a rule as a query', () => {
	it('writes any-of as a choice and all-of as a list', () => {
		expect(ruleText({ field: 'tags', how: 'any', values: 'a, b' })).toBe('tags:a OR tags:b');
		expect(ruleText({ field: 'tags', how: 'all', values: 'a, b' })).toBe('tags:a,b');
	});

	it('writes none-of as each one excluded', () => {
		expect(ruleText({ field: 'tags', how: 'none', values: 'a, b' })).toBe('-tags:a -tags:b');
	});

	it('writes the presence questions without values', () => {
		expect(ruleText({ field: 'people', how: 'empty', values: '' })).toBe('-people');
		expect(ruleText({ field: 'people', how: 'present', values: '' })).toBe('people:any');
	});

	it('quotes a value that would otherwise come apart', () => {
		expect(ruleText({ field: 'people', how: 'any', values: 'Jane Doe' })).toBe('people:"Jane Doe"');
		expect(ruleText({ field: 'tags', how: 'all', values: 'beach party, sunset' })).toBe(
			'tags:"beach party",sunset'
		);
	});

	it('is nothing at all for a row nobody filled in', () => {
		expect(ruleText({ field: 'tags', how: 'any', values: '' })).toBe('');
		expect(ruleText({ field: 'tags', how: 'any', values: '  ,  ' })).toBe('');
	});
});

describe('what the Filters screen may take apart', () => {
	it('takes a plain row apart', () => {
		const row = rowFor(
			clause({ query: 'tags:a OR tags:b', field: 'tags', values: ['a', 'b'], match: 'any' })
		);
		expect(row).toEqual({ field: 'tags', how: 'any', values: 'a, b' });
	});

	it('takes an exclusion and a presence question apart', () => {
		expect(
			rowFor(clause({ query: '-tags:beach', field: 'tags', values: ['beach'], negated: true }))
		).toEqual({ field: 'tags', how: 'none', values: 'beach' });
		expect(
			rowFor(clause({ query: '-people', field: 'people', negated: true, present: false }))
		).toEqual({ field: 'people', how: 'empty', values: '' });
	});

	it('refuses a choice of exclusions, which no row means', () => {
		expect(
			rowFor(
				clause({
					query: '-tags:a OR -tags:b',
					field: 'tags',
					values: ['a', 'b'],
					negated: true,
					match: 'all'
				})
			)
		).toBeNull();
	});

	it('refuses a list nested inside a choice, which a flat row would flatten', () => {
		expect(
			rowFor(
				clause({
					query: 'tags:c OR tags:a,b',
					field: 'tags',
					values: ['c', 'a', 'b'],
					match: 'any'
				})
			)
		).toBeNull();
	});

	it('refuses a choice that names no single field', () => {
		expect(
			rowFor(clause({ query: 'people:b OR tags:a', field: null, values: ['b', 'a'], match: 'any' }))
		).toBeNull();
	});

	it('lets a one-value control read a plain value or a presence question', () => {
		expect(singleFor(clause({ query: 'type:video', field: 'type', values: ['video'] }))).toBe(
			'video'
		);
		expect(
			singleFor(clause({ query: 'rating:none', field: 'rating', negated: true, present: false }))
		).toBe('none');
		expect(singleFor(clause({ query: 'rating:any', field: 'rating', present: true }))).toBe('any');
	});

	it('refuses to read an EXCLUDED value into a one-value control', () => {
		expect(
			singleFor(clause({ query: '-type:video', field: 'type', values: ['video'], negated: true }))
		).toBeNull();
	});
});

describe('the query the top box reads out of an address', () => {
	it('reads nothing where the screen has a search box of its own', () => {
		expect(addressQuery(new URLSearchParams('q=nat'), true)).toBe('');
	});

	it('reads q where the top box is the only box on the screen', () => {
		expect(addressQuery(new URLSearchParams('q=nat'), false)).toBe('nat');
		expect(addressQuery(new URLSearchParams(''), false)).toBe('');
	});
});

describe('following the address back into the box', () => {
	it('follows an address the box has not seen before', () => {
		expect(readAddress('tags:beach', null, '')).toBe('follow');
		expect(readAddress('tags:beach', 'tags:sunset', 'tags:sunset')).toBe('follow');
	});

	it('reads an empty address once, so an empty box is a thing it can say', () => {
		expect(readAddress('', null, '')).toBe('record');
		expect(readAddress('', '', 'tags:beach')).toBe('ignore');
	});

	it('leaves half-typed text alone when the address has not moved', () => {
		expect(readAddress('', '', '- tag')).toBe('ignore');
		expect(readAddress('tags:beach', 'tags:beach', 'tags:beach and mo')).toBe('ignore');
	});

	it('writes down an address that agrees with the box rather than re-reading it', () => {
		expect(readAddress('tags:beach', null, 'tags:beach')).toBe('record');
		expect(readAddress('tags:beach', null, '  tags:beach  ')).toBe('record');
	});
});

describe('how much of each band the dropdown draws', () => {
	function history(count: number): SearchBox {
		const made = new SearchBox();
		made.suggestions = offered({
			recent: Array.from({ length: count }, (_, at) => ran(`search ${at}`))
		});
		return made;
	}

	it('draws five of a band and offers the rest', () => {
		const box = history(12);
		const rows = box.rows;

		expect(rows.filter((row) => row.kind === 'recent')).toHaveLength(5);
		expect(rows.at(-1)).toEqual({ kind: 'more', group: 'recent', reveals: 5 });
	});

	it('offers nothing extra when the whole band already fits', () => {
		expect(history(5).rows.some((row) => row.kind === 'more')).toBe(false);
		expect(history(1).rows.some((row) => row.kind === 'more')).toBe(false);
	});

	it('promises what it will actually show, not always five', () => {
		expect(history(7).rows.at(-1)).toEqual({ kind: 'more', group: 'recent', reveals: 2 });
	});

	it('shows as many more as are drawn, and stops offering once there are none left', () => {
		const box = history(32);

		box.showMore('recent');
		expect(box.rows.filter((row) => row.kind === 'recent')).toHaveLength(10);
		expect(box.rows.at(-1)).toEqual({ kind: 'more', group: 'recent', reveals: 10 });

		box.showMore('recent');
		expect(box.rows.filter((row) => row.kind === 'recent')).toHaveLength(20);
		expect(box.rows.at(-1)).toEqual({ kind: 'more', group: 'recent', reveals: 12 });

		box.showMore('recent');
		expect(box.rows.filter((row) => row.kind === 'recent')).toHaveLength(32);
		expect(box.rows.some((row) => row.kind === 'more')).toBe(false);
	});

	it('cuts each band on its own', () => {
		const box = new SearchBox();
		box.suggestions = offered({
			recent: Array.from({ length: 9 }, (_, at) => ran(`search ${at}`)),
			filters: Array.from({ length: 9 }, (_, at) => ({
				field: `f${at}`,
				token: `f${at}:`,
				label: `Filter ${at}`,
				hint: '',
				example: '',
				set_from: null
			})) as Suggestions['filters']
		});

		box.showMore('recent');

		expect(box.rows.filter((row) => row.kind === 'recent')).toHaveLength(9);
		expect(box.rows.filter((row) => row.kind === 'filter')).toHaveLength(5);
	});

	it('goes back to five when the answer changes', () => {
		const box = history(12);
		box.showMore('recent');
		expect(box.rows.filter((row) => row.kind === 'recent')).toHaveLength(10);

		box.suggestions = offered({
			recent: Array.from({ length: 12 }, (_, at) => ran(`later ${at}`))
		});

		expect(box.rows.filter((row) => row.kind === 'recent')).toHaveLength(5);
	});
});
