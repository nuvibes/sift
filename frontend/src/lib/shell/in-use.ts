// SPDX-License-Identifier: AGPL-3.0-or-later

import { api } from '$lib/api/client';
import { onInput } from './person-input';

export const IN_USE_EVERY_MS = 20_000;

export function beatWhileInUse(): () => void {
	let resting: ReturnType<typeof setTimeout> | undefined;
	let heardSince = false;

	function beat(): void {
		heardSince = false;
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
