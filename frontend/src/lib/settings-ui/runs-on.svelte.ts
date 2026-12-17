/* LIVE: nothing moves it (Automatic settles at a restart or a fallback; each pane reads it again as it opens) */
/* What each feature's Automatic device settled on, read once from the server for the panes that
 * say where a feature runs: `CPU`, or `GPU: <the card's own name>`. */
import { api } from '$lib/api/client';
import type { ModelsOfferView as Offer } from '$lib/library/models-offer';

class RunsOn {
	/* By feature key (`faces`, `semantic`, `watermarks`); empty until read, or when not readable. */
	byFeature = $state<Record<string, string>>({});

	async read(): Promise<void> {
		try {
			const offer = await api.get<Offer>('/performance/models');
			this.byFeature = Object.fromEntries(offer.pieces.map((one) => [one.key, one.runs_on]));
		} catch {
			// Left as it was: Automatic said alone is true, only less precise.
		}
	}
}

export const runsOn = new RunsOn();
