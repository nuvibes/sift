// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Whether the page an act was asked on is still the one being looked at once the act's answer
 * comes. A page's `$derived` id cannot say: once the page is taken down it keeps its last value.
 */

import { onDestroy } from 'svelte';
import { navigating, page } from '$app/state';

export interface StillHere {
	/** Whether the person may still be moved from here: the page stands on `asked` (or, asked with
	 * nothing, stands at all) and no press to another screen is on its way. */
	(asked?: string): boolean;
	/** Whether what the page holds is still about `asked`, for a write to its own state: a press on
	 * its way may yet come to nothing, and the page must not be left busy by it. */
	about: (asked: string) => boolean;
}

/** Called once as a page is set up, with which thing it is about: `stillHere(() => id)`. */
export function stillHere(about: () => string = () => ''): StillHere {
	let left = false;
	onDestroy(() => (left = true));
	const stands = (asked?: string) => !left && (asked === undefined || asked === about());
	return Object.assign((asked?: string) => stands(asked) && !leaving(), { about: stands });
}

/** A press to another address has not landed; a change of tab on this one is not leaving. */
function leaving(): boolean {
	const to = navigating.to?.url.pathname;
	return to !== undefined && to !== page.url.pathname;
}
