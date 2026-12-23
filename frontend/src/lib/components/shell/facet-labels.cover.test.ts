import { describe, expect, it } from 'vitest';

import { facetNameKnown, facetValueLabel, rememberFacetNames } from './facet-labels';

/* The store is bounded, so a long session cannot keep every name it was ever sent. */
const KEPT_AT_MOST = 2000;

function send(facet: string, from: number, count: number): void {
	rememberFacetNames(
		facet,
		Array.from({ length: count }, (_, at) => ({
			value: `id-${from + at}`,
			label: `name ${from + at}`,
			count: 1
		}))
	);
}

describe('the names kept for ids', () => {
	it('drops the oldest name once more than the limit were sent, and keeps the rest', () => {
		send('tags', 0, KEPT_AT_MOST);
		expect(facetValueLabel('tags', 'id-0')).toBe('name 0');

		send('tags', KEPT_AT_MOST, 2);

		expect(facetNameKnown('tags', 'id-0')).toBe(false);
		expect(facetNameKnown('tags', 'id-1')).toBe(false);
		expect(facetValueLabel('tags', 'id-0')).toBe('id-0');
		expect(facetValueLabel('tags', 'id-2')).toBe('name 2');
		expect(facetValueLabel('tags', `id-${KEPT_AT_MOST + 1}`)).toBe(`name ${KEPT_AT_MOST + 1}`);
	});

	it('keeps a name that was sent again over ones sent before it', () => {
		send('studios', 0, KEPT_AT_MOST);
		send('studios', 0, 1);
		send('studios', KEPT_AT_MOST, 1);

		expect(facetNameKnown('studios', 'id-0')).toBe(true);
		expect(facetNameKnown('studios', 'id-1')).toBe(false);
	});
});
