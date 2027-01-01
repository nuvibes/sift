import { ModelFetchWatch } from '$lib/jobs/model-fetch';
import { FETCHING_WEIGHTS, faceSettings, type FaceSettings } from '$lib/people/faces.svelte';

class ModelFetch extends ModelFetchWatch {
	settled = $state<FaceSettings | null>(null);

	constructor() {
		super(FETCHING_WEIGHTS, async () => {
			const state = await faceSettings().catch(() => null);
			this.settled = state;
			return state?.ready
				? 'Sift downloaded the models. You can use facial recognition now.'
				: null;
		});
	}
}

export const modelFetch = new ModelFetch();
