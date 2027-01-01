import { redirect } from '@sveltejs/kit';

import { movedAddress } from '$lib/shell/moved';

export function load({ url }: { url: URL }): void {
	const now = movedAddress('platforms');
	if (now) redirect(308, `/${now}${url.search}`);
}
