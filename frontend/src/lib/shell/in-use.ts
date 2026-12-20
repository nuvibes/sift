// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * While a person gives this page input, the device running Sift is told so, and its background work
 * steps back for them as it does for somebody at its own keyboard. An idle page sends nothing.
 */

import { api } from '$lib/api/client';
import { onInput } from './person-input';

/** The most often a page beats: a third of eco mode's minute, so one lost beat never ends it. */
export const IN_USE_EVERY_MS = 20_000;

/** Beat on input, at most every `IN_USE_EVERY_MS`; returns the way to stop. */
export function beatWhileInUse(): () => void {
	let resting: ReturnType<typeof setTimeout> | undefined;
	let heardSince = false;

	function beat(): void {
		heardSince = false;
		// A lost beat costs nothing: the next input sends another.
		void api.post('/jobs/in-use').catch(() => {});
		resting = setTimeout(rested, IN_USE_EVERY_MS);
	}

	function rested(): void {
		resting = undefined;
		if (heardSince) beat();
	}

	const unlisten = onInput(() => {
		if (resting === undefined) beat();
		else heardSince = true;
	});

	return () => {
		unlisten();
		clearTimeout(resting);
	};
}
