/* The model download, followed from outside any one screen. */

import { ModelFetchWatch } from '$lib/jobs/model-fetch';
import { FETCHING_MODELS, watermarkStatus } from '$lib/library/watermarks.svelte';

class ModelFetch extends ModelFetchWatch {
	constructor() {
		super(FETCHING_MODELS, async () => {
			const state = await watermarkStatus().catch(() => null);
			return state?.ready
				? 'Sift downloaded the models. You can use watermark recognition now.'
				: null;
		});
	}
}

export const modelFetch = new ModelFetch();
