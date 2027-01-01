import { describe, expect, it } from 'vitest';

import {
	hrefOf,
	hrefOfPiece,
	markOf,
	markOfLinkKind,
	markWords,
	sinceOf,
	spanText,
	whenText,
	type HistoryEvent,
	type HistoryLink
} from './history';

function link(over: Partial<HistoryLink> = {}): HistoryLink {
	return { kind: 'person', id: 'p1', name: 'Ada Lumen', href: null, gone: false, ...over };
}

describe('where a named thing lives', () => {
	it('is the entity page for each kind that has one', () => {
		expect(hrefOf(link({ kind: 'person', id: 'p1' }))).toBe('/people/p1');
		expect(hrefOf(link({ kind: 'site', id: 'pf1' }))).toBe('/sites/pf1');
		expect(hrefOf(link({ kind: 'tag', id: 't1' }))).toBe('/tags/t1');
		expect(hrefOf(link({ kind: 'collection', id: 'c1' }))).toBe('/collections/c1');
		expect(hrefOf(link({ kind: 'photo_set', id: 's1' }))).toBe('/photo-sets/s1');
	});

	it('never sends a username to a page of its own, which no longer exists', () => {
		expect(hrefOf(link({ kind: 'username', id: 'ac 1' }))).toBe('/browse?username=ac%201');
		expect(
			hrefOf(
				link({
					kind: 'username',
					id: 'ac1',
					name: 'esmewrenfield',
					href: '/people/p1',
					gone: false
				})
			)
		).toBe('/people/p1');
		expect(hrefOf(link({ kind: 'username', id: 'ac1' }))).not.toContain('/accounts/');
	});

	it('is the library narrowed to it for a folder, because a folder has no page', () => {
		expect(hrefOf(link({ kind: 'folder', id: 'holiday/2024' }))).toBe('/browse?in=holiday%2F2024');
	});

	it("is the server's own address where the line hands one over", () => {
		expect(
			hrefOf(
				link({
					kind: 'files',
					id: 'p1',
					name: '1,200 files',
					href: '/browse?people=Ada%20Lumen',
					gone: false
				})
			)
		).toBe('/browse?people=Ada%20Lumen');
	});

	it('takes the address over the page even for a kind that has one', () => {
		expect(hrefOf(link({ kind: 'person', id: 'p1', href: '/browse?people=Ada%20Lumen' }))).toBe(
			'/browse?people=Ada%20Lumen'
		);
	});

	it('is nothing at all for one of those that arrives without one', () => {
		expect(hrefOf(link({ kind: 'files', id: 'p1', name: '1,200 files' }))).toBeNull();
	});

	it('is nothing at all for a kind this build has no page for', () => {
		expect(hrefOf(link({ kind: 'something_later' }))).toBeNull();
	});
});

describe('the mark', () => {
	it('says WHICH of the three ways it arrived, when the row can say', () => {
		expect(markOf('named', 'folder')).toBe('folder_supervised');
		expect(markOf('tagged', 'stash')).toBe('inventory_2');
		expect(markOf('face_run', 'faces')).toBe('familiar_face_and_zone');
	});

	it('falls back to the kind when the row cannot say', () => {
		expect(markOf('named', null)).toBe('person');
		expect(markOf('tagged')).toBe('shoppingmode');
		expect(markOf('filed', undefined)).toBe('public');
	});

	it('falls back to the kind for a `via` this build does not know', () => {
		expect(markOf('named', 'something_later')).toBe('person');
	});

	it("wears the act's own glyph and words on a tag Sift made for a copy", () => {
		expect(markOf('added', 'produced', 'compress')).toBe('compress');
		expect(markOf('added', 'produced', 'edit')).toBe('design_services');
		expect(markWords({ via: 'produced', how: 'compress', means: 'x', actor: 'sift' })).toBe(
			'Sift, while compressing files'
		);
		expect(markWords({ via: 'produced', how: 'edit', means: 'x', actor: 'sift' })).toBe(
			'Sift, while editing files'
		);
		expect(markOf('added', 'produced', null)).toBe('auto_fix_high');
		expect(markWords({ via: 'produced', means: 'x', actor: 'sift' })).toBe(
			'Sift, while creating a copy'
		);
	});

	it('says WHICH VERB made a copy, the same way at both ends of the row', () => {
		expect(markOf('copied_into', null, 'trim')).toBe('content_cut');
		expect(markOf('copied_from', null, 'trim')).toBe('content_cut');
		expect(markOf('copied_into', null, 'compress')).toBe('compress');
		expect(markOf('copied_into', null, 'gif')).toBe('gif');
	});

	it('falls back to the copy glyph for a verb this build has no mark for', () => {
		expect(markOf('copied_into', null, 'edit')).toBe('file_copy');
		expect(markOf('copied_from', null, 'resize')).toBe('file_copy');
		expect(markOf('copied_into', null, null)).toBe('file_copy');
	});

	it('says "something happened" for a kind this build does not know', () => {
		expect(markOf('something_later')).toBe('info');
	});
});

describe('where a group of unnamed faces goes', () => {
	it('is the pile screen in the organizer, which is where a name is put to one', () => {
		expect(hrefOf(link({ kind: 'face_pile', id: 'g1', name: 'a face' }))).toBe(
			'/organize/faces-to-name/g1'
		);
	});
});

describe('a field a stash-box filled in', () => {
	it('is a chip with nothing to press, under the mark an edit wears', () => {
		expect(hrefOf(link({ kind: 'field', id: 'birthdate', name: 'birthdate' }))).toBeNull();
		expect(markOfLinkKind('field')).toBe('edit');
	});
});

describe('what a mark means, in words', () => {
	it("reads a task's words out of the same table its glyph came from", () => {
		expect(markWords({ via: 'folder', means: 'A person named in a file', actor: 'sift' })).toBe(
			'Sift, from a folder name'
		);
		expect(markWords({ via: 'stash', means: 'x', actor: 'stash_box' })).toBe('A stash-box');
	});

	it("says the server's words for a kind, and for a task whose glyph it does not know", () => {
		expect(markWords({ via: null, means: 'Paused', actor: 'you' })).toBe('Paused');
		expect(markWords({ via: 'something_later', means: 'Renamed', actor: 'sift' })).toBe('Renamed');
	});

	it('says something rather than nothing for a reply that sent no words', () => {
		expect(markWords({ via: null, means: '', actor: 'sift' })).toBe(
			"This version of Sift can't show this entry"
		);
		expect(markWords({ via: null, means: '', actor: 'you' })).toBe('You did this');
	});
});

describe('where one piece of a line goes', () => {
	const piece = (over: Partial<Parameters<typeof hrefOfPiece>[0]> = {}) => ({
		text: 'Ada Lumen',
		kind: 'person' as string | null,
		id: 'p1' as string | null,
		href: null as string | null,
		gone: false,
		rest: [],
		lead: '',
		...over
	});

	it("goes to the kind's own page, or to the server's address where it sent one", () => {
		expect(hrefOfPiece(piece())).toBe(
			hrefOf({ kind: 'person', id: 'p1', name: 'x', href: null, gone: false })
		);
		expect(hrefOfPiece(piece({ kind: 'files', href: '/browse?people=x' }))).toBe(
			'/browse?people=x'
		);
	});

	it('goes nowhere for plain words or a thing that has gone', () => {
		expect(hrefOfPiece(piece({ kind: null, id: null }))).toBeNull();
		expect(hrefOfPiece(piece({ gone: true }))).toBeNull();
	});

	it('goes to the address of a place the server named without a kind', () => {
		expect(hrefOfPiece(piece({ kind: null, id: null, href: '/organize/faces' }))).toBe(
			'/organize/faces'
		);
	});

	it('picks a download out on the Downloads queue', () => {
		expect(hrefOfPiece(piece({ kind: 'download', id: 'd1' }))).toBe('/downloads?row=d1');
	});
});

describe('when a line that stands for a run happened', () => {
	const noon = new Date(2026, 8, 12, 12, 0, 0).getTime() / 1000;

	it('says the span with the date once, from the first of the run to the last', () => {
		const said = spanText(noon + 3600, noon);

		expect(said.startsWith(`${whenText(noon)} \u2014 `)).toBe(true);
		expect(said).not.toBe(whenText(noon + 3600));
		expect(said.split(String(new Date(noon * 1000).getFullYear())).length).toBe(2);
	});

	it('is the one moment for a line that is one act', () => {
		expect(spanText(noon, null)).toBe(whenText(noon));
		expect(spanText(noon, noon)).toBe(whenText(noon));
		expect(spanText(null, noon)).toBe(whenText(null));
	});

	it("reads the run's start off the event, and nothing where the event has none", () => {
		const event = { at: noon, what: 'x' } as unknown as HistoryEvent;

		expect(sinceOf(event)).toBeNull();
		expect(sinceOf({ ...event, since: noon - 60 } as HistoryEvent)).toBe(noon - 60);
	});
});
