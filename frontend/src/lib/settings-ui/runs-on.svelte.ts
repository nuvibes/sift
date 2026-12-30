/* LIVE: nothing moves it (Automatic settles at a restart or a fallback; each pane reads it again as it opens, and once a check lands) */
/* What each feature's Automatic device settled on, read once from the server for the panes that
 * say where a feature runs: `CPU`, or `GPU: <the card's own name>`. */
import { api } from '$lib/api/client';
import type { ModelsOfferView as Offer } from '$lib/library/models-offer';

class RunsOn {
	/* By feature key (`faces`, `semantic`, `watermarks`); empty until read, or when not readable. */
	byFeature = $state<Record<string, string>>({});

	/* How often what was asked stopped being worth keeping. */
	#dropped = 0;

	/** Read it, and again each time the server has finished checking what the models can run on.
	 * Called while a pane is set up, with whether that pane says it is still being checked. */
	readOnceKnown(checking: () => boolean): void {
		const waiting = $derived(checking());
		$effect(() => {
			if (waiting) this.unknown();
			else void this.read();
		});
	}

	/** Nothing is known: Automatic is said alone, and an answer on its way is not kept. */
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
		} catch {
			// Left as it was: Automatic said alone is true, only less precise.
		}
	}
}

export const runsOn = new RunsOn();
