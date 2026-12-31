/* The one press that downloads every model, followed from Browse and from Settings alike. */

import { ModelFetchWatch } from '$lib/jobs/model-fetch';

/** The job kind, as the queue knows it. Must match `MODELS_ALL` in the performance slice. */
const MODELS_ALL = 'models_all';

export const modelsWatch = new ModelFetchWatch(
	MODELS_ALL,
	async (row) =>
		row?.state === 'done'
			? 'Sift downloaded the models and turned on Faces, Smart Search and Watermarks.'
			: null,
	'the models'
);
