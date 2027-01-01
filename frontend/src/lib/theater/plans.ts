import { ApiError } from '$lib/api/client';
import { capabilitiesWithout } from '$lib/player/capabilities';
import { planFor, type PlaybackPlan } from '$lib/player/playback';

export class Plans {
	away: string | null = null;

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

	converted(id: string, codec: string | null | undefined): Promise<PlaybackPlan | null> {
		return this.of(id, () => planFor(id, capabilitiesWithout(codec), { fallback: true }));
	}
}
