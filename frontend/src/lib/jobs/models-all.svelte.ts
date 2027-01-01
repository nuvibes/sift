import { ModelFetchWatch } from '$lib/jobs/model-fetch';

const MODELS_ALL = 'models_all';

export const modelsWatch = new ModelFetchWatch(
	MODELS_ALL,
	async (row) =>
		row?.state === 'done'
			? 'Sift downloaded the models and turned on Faces, Smart Search and Watermarks.'
			: null,
	'the models'
);
