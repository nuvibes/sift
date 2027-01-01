// SPDX-License-Identifier: AGPL-3.0-or-later

import { onDestroy } from 'svelte';
import { navigating, page } from '$app/state';

export interface StillHere {
	(asked?: string): boolean;
	about: (asked: string) => boolean;
}

export function stillHere(about: () => string = () => ''): StillHere {
	let left = false;
	onDestroy(() => (left = true));
	const stands = (asked?: string) => !left && (asked === undefined || asked === about());
	return Object.assign((asked?: string) => stands(asked) && !leaving(), { about: stands });
}

function leaving(): boolean {
	const to = navigating.to?.url.pathname;
	return to !== undefined && to !== page.url.pathname;
}
