import { ModelFetchWatch } from '$lib/jobs/model-fetch';

export const ACCEL_INSTALL = 'accel_install';

export const accelWatch = new ModelFetchWatch(
	ACCEL_INSTALL,
	async (row) =>
		row?.state === 'done' ? 'The download finished. Test the GPU to make sure it works.' : null,
	'GPU support'
);
