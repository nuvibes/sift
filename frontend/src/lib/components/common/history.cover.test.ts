/* The things a History line names that are not on every library's first page: songs, faces, fields,
 * guests and what failed. */
import { describe, expect, it } from 'vitest';

import { entityKindOf, FAILED_KIND, hrefOf, markOfLinkKind, type HistoryLink } from './history';

const link = (kind: string, more: Partial<HistoryLink> = {}): HistoryLink =>
	({ kind, id: 'x1', name: 'marram', href: null, ...more }) as HistoryLink;

describe('a song', () => {
	it('has a page of its own and a cover to ask for', () => {
		expect(hrefOf(link('song'))).toBe('/songs/x1');
		expect(entityKindOf('song')).toBe('song');
	});
});

describe('a thing with no page', () => {
	it.each([
		['field', 'edit'],
		['faces', 'familiar_face_and_zone'],
		['login', 'group'],
		['guest_group', 'group'],
		[FAILED_KIND, 'warning']
	])('%s: is read under its own mark and goes nowhere by itself', (kind, mark) => {
		expect(hrefOf(link(kind))).toBeNull();
		expect(markOfLinkKind(kind)).toBe(mark);
		expect(entityKindOf(kind), 'a cover would be asked for that nothing has').toBeNull();
	});

	it.each(['login', 'guest_group'])('%s: goes to the list the server says holds it', (kind) => {
		const href = '/settings/guests';
		expect(hrefOf(link(kind, { href }))).toBe(href);
	});
});
