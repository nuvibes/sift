/* The Requests page's old address: a redirect to the Swaps page, landing on its Requests. */
import { expect, it } from 'vitest';

import { load } from './+page';

it('moves for good to Requests on the Swaps page', () => {
	let went: { status: number; location: string } | undefined;
	try {
		load();
	} catch (thrown) {
		went = thrown as { status: number; location: string };
	}
	expect(went?.status).toBe(308);
	expect(went?.location).toBe('/swap#requests');
});
