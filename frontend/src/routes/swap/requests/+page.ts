import { redirect } from '@sveltejs/kit';

import { REQUESTS_HREF } from '$lib/swap/requests';

/* The old address of the Requests page: they are a section of the Swaps page. */
export function load(): void {
	redirect(308, REQUESTS_HREF);
}
