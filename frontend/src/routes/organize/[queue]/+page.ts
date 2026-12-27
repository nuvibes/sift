import { redirect } from '@sveltejs/kit';

import { movedAddress } from '$lib/organize/panels';

/* A queue that has been renamed is not a dead address. */
export function load({ params, url }: { params: Record<string, string>; url: URL }): void {
	const now = movedAddress(params.queue, url.search);
	if (now) redirect(308, now);
}
