/* Where a record's value leads: the page of the thing it names, or nowhere. */
import { describe, expect, it } from 'vitest';

import { linkFor, type FieldDescription } from './records.svelte';
import { pageOf } from './related.svelte';

const field = (over: Partial<FieldDescription>): FieldDescription =>
	({
		key: 'studio',
		subject: 'asset',
		label: 'Studio',
		kind: 'text',
		shown: 'record',
		editable: false,
		help: null,
		...over
	}) as FieldDescription;

describe('where a value of a record leads', () => {
	it('leads to the page of the thing the value names', () => {
		const to = linkFor(field({ links_to: 'site' }), { studio: 'Marram', studio_id: 's1' });

		expect(to).toEqual({ kind: 'site', id: 's1', href: pageOf('site', 's1') });
	});

	it('leads nowhere for a value that is only a word', () => {
		expect(linkFor(field({ links_to: null }), { studio: 'Marram', studio_id: 's1' })).toBeNull();
	});

	it('leads nowhere when the server sent the word without the thing it names', () => {
		expect(linkFor(field({ links_to: 'site' }), { studio: 'Marram' })).toBeNull();
		expect(linkFor(field({ links_to: 'site' }), { studio: 'Marram', studio_id: '' })).toBeNull();
	});

	it('leads nowhere for a kind of thing this client has no page for', () => {
		const to = linkFor(field({ links_to: 'constellation' as never }), { studio_id: 's1' });

		expect(to).toBeNull();
	});
});
