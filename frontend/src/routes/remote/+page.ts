import { redirect } from '@sveltejs/kit';

import { remoteGoesTo, THEATER_ON_A_PHONE } from '$lib/components/shell/nav';

export function load(): void {
	const to = remoteGoesTo(THEATER_ON_A_PHONE);
	if (to !== null) redirect(307, to);
}
