/* What a cell asks the server about a file before it plays one. */

import { ApiError } from '$lib/api/client';
import { capabilitiesWithout } from '$lib/player/capabilities';
import { planFor, type PlaybackPlan } from '$lib/player/playback';

export class Plans {
	/** The last file no copy of which could be read, to ask for again (`Cell.lookAgain`). */
	away: string | null = null;

	/** The server's plan for this file; null on a 404 and for a file no copy of which can be
	 * read now (gone from its folder, or its drive away); anything else asked once more. */
	async of(id: string, ask = () => planFor(id)): Promise<PlaybackPlan | null> {
		for (let attempt = 0; ; attempt += 1) {
			try {
				const plan = await ask();
				if (!plan.unreadable) return plan;
				this.away = id;
				return null;
			} catch (error) {
				if (error instanceof ApiError && error.status === 404) return null;
				if (attempt >= 1) throw error;
			}
		}
	}

	/** The same for a file the browser refused as it is: converted, without the codec it refused. */
	converted(id: string, codec: string | null | undefined): Promise<PlaybackPlan | null> {
		return this.of(id, () => planFor(id, capabilitiesWithout(codec), { fallback: true }));
	}
}
