import { redirect } from '@sveltejs/kit';

import { REQUESTS_HREF } from '$lib/swap/requests';

export function load(): void {
	redirect(308, REQUESTS_HREF);
}
