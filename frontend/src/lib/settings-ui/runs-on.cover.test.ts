import { afterEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { runsOn } from './runs-on.svelte';

afterEach(() => {
	runsOn.byFeature = {};
	vi.restoreAllMocks();
});

it('says what each feature runs on, and keeps that when a later read fails', async () => {
	const get = vi.spyOn(api, 'get').mockResolvedValue({
		pieces: [
			{ key: 'faces', runs_on: 'GPU: harbor card' },
			{ key: 'semantic', runs_on: 'CPU' }
		]
	} as never);
	const said = { faces: 'GPU: harbor card', semantic: 'CPU' };

	await runsOn.read();
	expect(get).toHaveBeenCalledExactlyOnceWith('/performance/models');
	expect(runsOn.byFeature).toEqual(said);

	get.mockRejectedValue(new Error('no answer'));
	await runsOn.read();
	expect(runsOn.byFeature).toEqual(said);
});
