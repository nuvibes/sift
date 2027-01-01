/* LIVE: nothing moves it (Automatic settles at a restart or a fallback; each pane reads it again as it opens, and once a check lands) */
import { api } from '$lib/api/client';
import type { ModelsOfferView as Offer } from '$lib/library/models-offer';

class RunsOn {
	byFeature = $state<Record<string, string>>({});

	#dropped = 0;

	readOnceKnown(checking: () => boolean): void {
		const waiting = $derived(checking());
		$effect(() => {
			if (waiting) this.unknown();
			else void this.read();
		});
	}

	unknown(): void {
		this.#dropped += 1;
		this.byFeature = {};
	}

	async read(): Promise<void> {
		const mine = this.#dropped;
		try {
			const offer = await api.get<Offer>('/performance/models');
			if (mine !== this.#dropped) return;
			this.byFeature = Object.fromEntries(offer.pieces.map((one) => [one.key, one.runs_on]));
		} catch {}
	}
}

export const runsOn = new RunsOn();
